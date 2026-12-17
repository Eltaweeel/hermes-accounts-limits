"""Accounts & Limits v5.0 runtime plugin.

Installed at ~/.hermes/plugins/accounts-limits/__init__.py so it survives `hermes update`.
Provides:
1. Principal-based Codex deduplication (ignores duplicate-principal rows like device_code
   without deleting them from auth.json) across select, choose, and mid-turn _rotate_to.
2. Clock-priming + user-configurable weighted pool routing (default 70/30, presets 50/50..90/10
   or any 5-95% custom split) for allowed round_robin providers (default: openai-codex only;
   never hijacks OpenRouter/xAI/etc.).
3. Per-chat account pinning (keyed by stable row id with legacy slot-letter migration)
   and automatic failover + UI runtime badge recording.
4. Seamless mid-session rebind at turn start without restarting the chat or desktop.
"""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_CANONICAL_RUNTIME_NAME = 'accounts_limits._runtime'
_LEGACY_RUNTIME_NAME = 'account_controls_runtime'
_INSTALL_LOCK = threading.Lock()
_HOOKS_INSTALLED = False
_HOOKS_SEAM: str | None = None
_RUNTIME_MOD = None
_SESSION_OVERRIDE = threading.local()
_PENDING_PICK = threading.local()
_FALLBACK_WARNED: set[str] = set()
_DEFAULT_WEIGHTED_PROVIDERS: frozenset[str] = frozenset({'openai-codex'})


def _weighted_pool_providers() -> frozenset[str]:
    raw = os.environ.get('HERMES_WEIGHTED_POOL_PROVIDERS', '').strip()
    if not raw:
        return _DEFAULT_WEIGHTED_PROVIDERS
    items = {p.strip() for p in raw.split(',') if p.strip()}
    return frozenset(items) if items else _DEFAULT_WEIGHTED_PROVIDERS


def _warn_once(tag: str, message: str) -> None:
    if tag not in _FALLBACK_WARNED:
        _FALLBACK_WARNED.add(tag)
        logger.warning(message)


def _load_runtime():
    global _RUNTIME_MOD
    rt_path = (Path(__file__).resolve().parent / 'dashboard' / 'account_controls_runtime.py').resolve()

    # If a sibling plugin already loaded our exact file under the legacy name, reuse it as canonical.
    legacy = sys.modules.get(_LEGACY_RUNTIME_NAME)
    if legacy is not None:
        legacy_file = getattr(legacy, '__file__', None)
        if legacy_file:
            try:
                if Path(legacy_file).resolve() == rt_path:
                    sys.modules[_CANONICAL_RUNTIME_NAME] = legacy
                    _RUNTIME_MOD = legacy
                    return legacy
            except OSError:
                pass

    canonical = sys.modules.get(_CANONICAL_RUNTIME_NAME)
    if canonical is not None:
        sys.modules.setdefault(_LEGACY_RUNTIME_NAME, canonical)
        _RUNTIME_MOD = canonical
        return canonical

    if _RUNTIME_MOD is not None:
        return _RUNTIME_MOD

    spec = importlib.util.spec_from_file_location(_CANONICAL_RUNTIME_NAME, rt_path)
    if spec is None or spec.loader is None:
        raise ImportError(f'Unable to load runtime spec from {rt_path}')
    mod = importlib.util.module_from_spec(spec)
    sys.modules[_CANONICAL_RUNTIME_NAME] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception:
        sys.modules.pop(_CANONICAL_RUNTIME_NAME, None)
        raise
    sys.modules.setdefault(_LEGACY_RUNTIME_NAME, mod)
    _RUNTIME_MOD = mod
    return mod


def _active_session_ids(extra_ids: list[str | None] | None = None) -> list[str]:
    rt = _load_runtime()
    # An explicit chat must never inherit the ambient chat's binding or telemetry.
    if extra_ids:
        return rt._normalize_session_ids(extra_ids)
    override = getattr(_SESSION_OVERRIDE, 'ids', None)
    if isinstance(override, (list, tuple)):
        return rt._normalize_session_ids(override)
    return rt._normalize_session_ids(rt.current_session_ids())


def _entry_to_dict(entry: Any) -> dict[str, Any]:
    extra = getattr(entry, 'extra', None)
    if not isinstance(extra, dict):
        extra = {}
    row = {
        'id': getattr(entry, 'id', None),
        'label': getattr(entry, 'label', None),
        'access_token': getattr(entry, 'access_token', None),
        'disabled': getattr(entry, 'disabled', False),
        'last_status': getattr(entry, 'last_status', 'ok'),
        'priority': getattr(entry, 'priority', 0),
    }
    for ts_key in ('added_at', 'created_at'):
        val = extra.get(ts_key)
        if val is None:
            try:
                val = getattr(entry, ts_key, None)
            except AttributeError:
                val = None
        if val is not None:
            row[ts_key] = val
    return row


def _dedupe_pool_entries(provider: str, entries: list[Any], all_entries: list[Any]):
    """For openai-codex, map each available entry to its canonical slot key and drop duplicate-principal rows."""
    rt = _load_runtime()
    if provider != 'openai-codex':
        key_by_id = {str(getattr(e, 'id', '')): str(getattr(e, 'id', '')) for e in all_entries}
        return list(entries), key_by_id, None

    all_dicts = [_entry_to_dict(e) for e in all_entries]
    deduped = rt.dedupe_codex_rows(all_dicts)
    canonical_ids = {str(item['row'].get('id') or '') for item in deduped['canonical']}
    key_by_id = dict(deduped['id_to_key'])

    # Keep ONLY canonical entries (never route through duplicate-principal shadow rows
    # like device_code when the canonical account row is exhausted/in cooldown).
    result = [
        e for e in entries
        if str(getattr(e, 'id', '') or '') in canonical_ids
    ]
    result.sort(
        key=lambda e: (int(getattr(e, 'priority', 0) or 0), key_by_id.get(str(getattr(e, 'id', '')), '')),
    )
    return result, key_by_id, deduped


def _primary_id_for_provider(
    home: Path,
    provider: str,
    deduped_entries: list[Any],
    deduped_meta: dict[str, Any] | None,
) -> str:
    rt = _load_runtime()
    if provider == 'openai-codex' and deduped_meta is not None:
        pid = rt.resolve_codex_primary_id(home, deduped_meta)
        if pid:
            return pid
    return str(getattr(deduped_entries[0], 'id', '') or '')


def _match_pinned_entry(
    deduped_avail: list[Any],
    key_by_id: dict[str, str],
    pinned_key: str,
    pinned_id: str | None,
) -> Any | None:
    # 1. Stable row id match takes precedence over mutable slot letters.
    if pinned_id:
        for cand in deduped_avail:
            if str(getattr(cand, 'id', '') or '') == pinned_id:
                return cand
        # If a stable row id was stored, do NOT accidentally match a different row that inherited its letter.
        return None
    # 2. Legacy slot-letter or raw row-id match (never ambiguous display labels).
    for cand in deduped_avail:
        cid = str(getattr(cand, 'id', '') or '')
        ckey = key_by_id.get(cid, cid)
        if pinned_key in (ckey, cid):
            return cand
    return None


def _detect_core_version() -> str | None:
    try:
        import hermes_constants
        ver = getattr(hermes_constants, 'HERMES_VERSION', None) or getattr(hermes_constants, '__version__', None)
        if isinstance(ver, str) and ver.strip():
            return ver.strip()
    except Exception:
        pass
    return None


def get_hooks_state() -> dict[str, Any]:
    return {'installed': _HOOKS_INSTALLED, 'seam': _HOOKS_SEAM}


def _observe_usage(core):
    """Record only unambiguous per-reply usage. Never guess from a pin or pool.current()."""
    from functools import wraps
    original = core.add_session_usage
    if getattr(original, '__accounts_limits__', False):
        return
    spec = importlib.util.spec_from_file_location('accounts_limits_observer', Path(__file__).parent / 'dashboard' / 'usage_analytics.py')
    if spec is None or spec.loader is None:
        raise ImportError('Missing analytics engine')
    ua = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ua)

    @wraps(original)
    def observe(agent, usage, *args, **kwargs):
        result = original(agent, usage, *args, **kwargs)
        try:
            pool = getattr(agent, '_credential_pool', None)
            cid = getattr(agent, '_credential_pool_entry_id', None)
            if not isinstance(cid, str) or not cid or not pool or pool.provider != agent.provider:
                return result
            if getattr(agent, '_fallback_activated', False) or hasattr(getattr(agent, 'client', None), 'consume_reference_usage'):
                return result
            if not getattr(agent, 'api_key', None) or pool.entry_id_for_api_key(agent.api_key) != cid:
                return result
            ua.record_account_usage(_load_runtime().default_hermes_home(), agent.provider, cid, agent.model, {
                'input_tokens': getattr(usage, 'input_tokens', 0), 'output_tokens': getattr(usage, 'output_tokens', 0),
                'cached_input_tokens': getattr(usage, 'cache_read_tokens', 0),
                'cache_creation_tokens': getattr(usage, 'cache_write_tokens', 0),
                'reasoning_tokens': getattr(usage, 'reasoning_tokens', 0),
            })
        except Exception:
            _warn_once('observer', 'accounts-limits: skipped an account usage observation')
        return result
    setattr(observe, '__accounts_limits__', True)
    core.add_session_usage = observe


def _install_hooks() -> None:
    global _HOOKS_INSTALLED, _HOOKS_SEAM
    with _INSTALL_LOCK:
        if _HOOKS_INSTALLED:
            return
        try:
            rt = _load_runtime()
        except Exception:
            _warn_once('load_runtime', 'accounts-limits: failed to load runtime module; hooks inactive')
            return

        core_version = _detect_core_version()
        try:
            from agent import credential_pool as cp_mod
        except Exception:
            rt.write_runtime_hooks_status(
                installed=False,
                seam='none',
                core_version=core_version,
                reason='core_agent_unavailable',
            )
            logger.debug('accounts-limits runtime hook skipped: core agent modules unavailable', exc_info=True)
            return

        revert_targets = []
        for mod_name in ('agent.agent_runtime_credentials', 'agent.agent_runtime_helpers'):
            try:
                mod = importlib.import_module(mod_name)
                if hasattr(mod, '_revert_credential_rotation'):
                    revert_targets.append(mod)
            except Exception:
                continue

        pool_cls = cp_mod.CredentialPool
        has_modern_seam = hasattr(pool_cls, '_strategy_pick') and hasattr(pool_cls, '_record_pick')
        has_legacy_seam = hasattr(pool_cls, '_select_unlocked')
        if not has_modern_seam and not has_legacy_seam:
            rt.write_runtime_hooks_status(
                installed=False,
                seam='none',
                core_version=core_version,
                reason='credential_pool_seam_missing',
            )
            _warn_once('missing_seam', 'accounts-limits: CredentialPool hooks unavailable on this Hermes version')
            return

        def _pick_from_available(self, available: list[Any], *, record_now: bool):
            rt_mod = _load_runtime()
            home = rt_mod.default_hermes_home()
            provider = str(getattr(self, 'provider', '') or '').strip()
            deduped_avail, key_by_id, deduped_meta = _dedupe_pool_entries(provider, available, list(self._entries))
            if not deduped_avail:
                if provider == 'openai-codex':
                    # Never route onto a duplicate-principal shadow row when canonical rows are exhausted.
                    return None, None
                deduped_avail = list(available)

            sids = _active_session_ids()
            binding = rt_mod.get_session_binding(home, sids, provider) if sids else None
            pinned_key = binding['account'] if binding else None
            pinned_id = binding.get('account_id') if binding else None
            if provider == 'openai-codex' and pinned_id and pinned_key:
                # Include cooled-down rows so a failover still names the correct origin.
                pinned_key = key_by_id.get(pinned_id, pinned_key)

            pending_meta: dict[str, Any] | None = None
            if pinned_key:
                entry = _match_pinned_entry(deduped_avail, key_by_id, pinned_key, pinned_id)
                if entry is not None:
                    cid = str(getattr(entry, 'id', '') or '')
                    ckey = key_by_id.get(cid, cid)
                    pending_meta = {
                        'kind': 'pin',
                        'home': home,
                        'provider': provider,
                        'sids': sids,
                        'entry_id': cid,
                        'pinned': pinned_key,
                        'active': ckey,
                        'active_label': getattr(entry, 'label', None) or ckey,
                        'failed_over': False,
                        'reason': None,
                    }
                else:
                    entry = deduped_avail[0]
                    cid = str(getattr(entry, 'id', '') or '')
                    alt_key = key_by_id.get(cid, cid)
                    logger.info(
                        'accounts-limits: pinned %s account %s unavailable for session %s; auto-failing over to %s',
                        provider, pinned_key, sids[0] if sids else '?', alt_key,
                    )
                    pending_meta = {
                        'kind': 'pin',
                        'home': home,
                        'provider': provider,
                        'sids': sids,
                        'entry_id': cid,
                        'pinned': pinned_key,
                        'active': alt_key,
                        'active_label': getattr(entry, 'label', None) or alt_key,
                        'failed_over': True,
                        'reason': f'Pinned {pinned_key} hit limit; auto-failed over to {alt_key}.',
                    }
                if record_now and pending_meta:
                    try:
                        rt_mod.record_session_runtime(
                            home,
                            session_ids=sids,
                            provider=provider,
                            pinned=pending_meta['pinned'],
                            active=pending_meta['active'],
                            active_label=pending_meta['active_label'],
                            failed_over=pending_meta['failed_over'],
                            reason=pending_meta['reason'],
                        )
                    except Exception:
                        pass
                return entry, pending_meta

            if (
                self._strategy == cp_mod.STRATEGY_ROUND_ROBIN
                and provider in _weighted_pool_providers()
                and len(deduped_avail) > 1
            ):
                avail_ids = [str(getattr(e, 'id', '') or '') for e in deduped_avail]
                legacy_map = {key_by_id.get(eid, eid): eid for eid in avail_ids if eid}
                primary_id = _primary_id_for_provider(home, provider, deduped_avail, deduped_meta)
                chosen_id, _reason = rt_mod.select_weighted_pool_slot(
                    home,
                    provider,
                    avail_ids,
                    primary_id,
                    record=record_now,
                    legacy_key_map=legacy_map,
                )
                entry = next((e for e in deduped_avail if str(getattr(e, 'id', '') or '') == chosen_id), deduped_avail[0])
                pending_meta = {
                    'kind': 'weighted',
                    'home': home,
                    'provider': provider,
                    'entry_id': str(getattr(entry, 'id', '') or ''),
                    'avail_ids': avail_ids,
                    'primary_id': primary_id,
                    'legacy_map': legacy_map,
                }
                return entry, pending_meta

            if self._strategy == cp_mod.STRATEGY_RANDOM:
                return cp_mod.random.choice(deduped_avail), None
            if self._strategy == cp_mod.STRATEGY_LEAST_USED and len(deduped_avail) > 1:
                return min(deduped_avail, key=lambda e: e.request_count), None
            return deduped_avail[0], None

        if has_modern_seam:
            if not getattr(pool_cls._strategy_pick, '__accounts_limits__', False):
                orig_strategy_pick = pool_cls._strategy_pick
                orig_record_pick = pool_cls._record_pick

                def _v4_strategy_pick(self, available):
                    _PENDING_PICK.meta = None
                    if not available:
                        return orig_strategy_pick(self, available)
                    try:
                        entry, pending = _pick_from_available(self, available, record_now=False)
                        if entry is None:
                            return None
                        _PENDING_PICK.meta = pending
                        return entry
                    except Exception:
                        _warn_once('strategy_pick_fallback', 'accounts-limits: _strategy_pick fell back to native')
                        return orig_strategy_pick(self, available)

                def _v4_record_pick(self, entry, available, *, count: bool = True):
                    pending = getattr(_PENDING_PICK, 'meta', None)
                    _PENDING_PICK.meta = None
                    if entry is None:
                        self._current_id = None
                        return None
                    if count:
                        try:
                            rt_mod = _load_runtime()
                            eid = str(getattr(entry, 'id', '') or '')
                            provider = str(getattr(self, 'provider', '') or '').strip()
                            if isinstance(pending, dict) and pending.get('provider') == provider and pending.get('entry_id') == eid:
                                if pending.get('kind') == 'pin':
                                    rt_mod.record_session_runtime(
                                        pending['home'],
                                        session_ids=pending['sids'],
                                        provider=provider,
                                        pinned=pending['pinned'],
                                        active=pending['active'],
                                        active_label=pending['active_label'],
                                        failed_over=pending['failed_over'],
                                        reason=pending['reason'],
                                    )
                                elif pending.get('kind') == 'weighted':
                                    rt_mod.select_weighted_pool_slot(
                                        pending['home'],
                                        provider,
                                        pending['avail_ids'],
                                        pending['primary_id'],
                                        record=True,
                                        legacy_key_map=pending.get('legacy_map'),
                                    )
                            rt_mod.touch_runtime_hooks_heartbeat(seam='strategy_pick', core_version=core_version)
                        except Exception:
                            _warn_once('record_pick_side_effect', 'accounts-limits: runtime state recording failed; continuing natively')
                    return orig_record_pick(self, entry, available, count=count)

                _v4_strategy_pick.__accounts_limits__ = True  # type: ignore[attr-defined]
                _v4_record_pick.__accounts_limits__ = True  # type: ignore[attr-defined]
                pool_cls._strategy_pick = _v4_strategy_pick
                pool_cls._record_pick = _v4_record_pick
            _HOOKS_SEAM = 'strategy_pick'
        else:
            if not getattr(pool_cls._select_unlocked, '__accounts_limits__', False):
                orig_select_unlocked = pool_cls._select_unlocked
                try:
                    orig_select_params = set(inspect.signature(orig_select_unlocked).parameters)
                except Exception:
                    orig_select_params = set()
                try:
                    from agent.credential_pool_selection import _serving as _filter_serving
                except Exception:
                    _filter_serving = None

                def _v4_select_unlocked(
                    self,
                    *,
                    refresh: bool = True,
                    count: bool = True,
                    model: str | None = None,
                    endpoint_url: str | None = None,
                    **extra_kwargs,
                ):
                    try:
                        available, pending_refresh = self._available_entries(clear_expired=True, refresh=refresh, model=model)
                        if endpoint_url is not None and callable(_filter_serving):
                            available = _filter_serving(available, endpoint_url)
                        if not available:
                            self._current_id = None
                            self._log_no_available_entries()
                            return None, pending_refresh
                        self._last_no_entries_log_at = None
                        entry, _pending = _pick_from_available(self, available, record_now=bool(count))
                        if entry is None:
                            self._current_id = None
                            self._log_no_available_entries()
                            return None, pending_refresh
                        if count:
                            entry = self._adopt(entry, persist=False, request_count=entry.request_count + 1)
                            try:
                                _load_runtime().touch_runtime_hooks_heartbeat(seam='select_unlocked', core_version=core_version)
                            except Exception:
                                pass
                        self._current_id = entry.id
                        return entry, pending_refresh
                    except Exception:
                        _warn_once('select_unlocked_fallback', 'accounts-limits: _select_unlocked fell back to native')
                        fallback_kw = {'refresh': refresh, 'count': count, 'model': model}
                        if 'endpoint_url' in orig_select_params:
                            fallback_kw['endpoint_url'] = endpoint_url
                        for k, v in extra_kwargs.items():
                            if k in orig_select_params:
                                fallback_kw[k] = v
                        return orig_select_unlocked(self, **fallback_kw)

                _v4_select_unlocked.__accounts_limits__ = True  # type: ignore[attr-defined]
                pool_cls._select_unlocked = _v4_select_unlocked
            _HOOKS_SEAM = 'select_unlocked'

        if revert_targets and not getattr(revert_targets[0]._revert_credential_rotation, '__accounts_limits__', False):
            orig_revert_rotation = revert_targets[0]._revert_credential_rotation

            def _v4_revert_credential_rotation(agent) -> None:
                orig_revert_rotation(agent)
                try:
                    if getattr(agent, '_fallback_activated', False):
                        return
                    pool = getattr(agent, '_credential_pool', None)
                    if pool is None:
                        return
                    provider = str(getattr(agent, 'provider', '') or '').strip()
                    pool_provider = str(getattr(pool, 'provider', '') or '').strip()
                    if not provider or (pool_provider and pool_provider != provider):
                        return
                    rt_mod = _load_runtime()
                    home = rt_mod.default_hermes_home()
                    agent_sid = getattr(agent, 'session_id', None)
                    sids = _active_session_ids([agent_sid] if isinstance(agent_sid, str) and agent_sid else None)
                    binding = rt_mod.get_session_binding(home, sids, provider) if sids else None
                    is_weighted_pool = (
                        getattr(pool, '_strategy', None) == cp_mod.STRATEGY_ROUND_ROBIN
                        and provider in _weighted_pool_providers()
                    )
                    if binding is None and not is_weighted_pool:
                        return
                    prev_override = getattr(_SESSION_OVERRIDE, 'ids', None)
                    _SESSION_OVERRIDE.ids = sids
                    try:
                        selected = pool.select(model=getattr(agent, 'model', None))
                    finally:
                        _SESSION_OVERRIDE.ids = prev_override
                    if selected is None:
                        return
                    current_id = getattr(agent, '_credential_pool_entry_id', None)
                    if getattr(selected, 'id', None) and selected.id != current_id:
                        agent._swap_credential(selected)
                except Exception:
                    _warn_once('turn_rebind_skipped', 'accounts-limits: turn-start rebind skipped due to runtime error')

            _v4_revert_credential_rotation.__accounts_limits__ = True  # type: ignore[attr-defined]
            for mod in revert_targets:
                mod._revert_credential_rotation = _v4_revert_credential_rotation

        try:
            _observe_usage(importlib.import_module('agent.turn_usage'))
        except Exception:
            _warn_once('observer_setup', 'accounts-limits: account observations unavailable')
        _HOOKS_INSTALLED = True
        rt.write_runtime_hooks_status(installed=True, seam=_HOOKS_SEAM or 'unknown', core_version=core_version)
        logger.info(
            'accounts-limits v%s runtime hooks installed (seam=%s)',
            rt.PLUGIN_VERSION,
            _HOOKS_SEAM,
        )


def register(ctx):
    """Install v4.2 weighted pool + per-chat account routing hooks."""
    _install_hooks()
