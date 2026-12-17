"""Accounts & Limits v5.0: credential metadata, configurable weighted pooling, live quotas & 90-day analytics. No secrets in responses."""

import hashlib
import importlib.util
import json
import logging
import math
import os
import re
import secrets
import shutil
import stat
import sys
import threading
import time
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

logger = logging.getLogger(__name__)

AGY_KEYS = ('A', 'B')
AGY_MODES = ('a_first', 'b_first', 'pool_ab', 'pool_ba')
AGY_BACKUP_LIMIT = 10
# Default aggregate usage keys; additional discovered Codex keys (C, D, ...) are included dynamically.
USAGE_KEYS = ('A', 'B', 'claude', 'antigravity-A', 'antigravity-B')
# 'antigravity' (= whichever account is live) stays accepted for older UIs.
TARGET_KEYS = USAGE_KEYS + ('antigravity',)
EFFECT = 'New credential selections only; existing requests are not rebound.'
AGY_EFFECT = 'Applies to new Antigravity workers. Running workers keep the previous login until they exit.'

_CANONICAL_RUNTIME_NAME = 'accounts_limits._runtime'
_LEGACY_RUNTIME_NAME = 'account_controls_runtime'
_QUOTA_MOD_NAME = 'accounts_limits._antigravity_quota'
_ANALYTICS_MOD_NAME = 'accounts_limits._usage_analytics'
_RUNTIME_MOD = None
_QUOTA_MOD = None
_ANALYTICS_MOD = None


def _log_sanitized_error(context: str, exc: BaseException) -> str:
    """Log only error ID + exception class (never message text, which may embed tokens)."""
    err_id = secrets.token_hex(4)
    logger.warning('accounts-limits [%s] %s failed (%s)', err_id, context, type(exc).__name__)
    return err_id


def _safe_chmod(path: Path, mode: int) -> None:
    if os.name == 'nt':
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _default_hermes_home() -> Path:
    try:
        from hermes_constants import get_hermes_home
        resolved = get_hermes_home()
        if resolved:
            return Path(resolved)
    except Exception:
        pass
    env = os.environ.get('HERMES_HOME', '').strip()
    if env:
        return Path(env)
    return Path.home() / '.hermes'


def _load_runtime_module():
    global _RUNTIME_MOD
    rt_path = Path(__file__).with_name('account_controls_runtime.py').resolve()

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
        raise ImportError(f'Unable to load runtime module from {rt_path}')
    module = importlib.util.module_from_spec(spec)
    sys.modules[_CANONICAL_RUNTIME_NAME] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(_CANONICAL_RUNTIME_NAME, None)
        raise
    sys.modules.setdefault(_LEGACY_RUNTIME_NAME, module)
    _RUNTIME_MOD = module
    return module


def _load_quota_module():
    global _QUOTA_MOD
    if _QUOTA_MOD is not None:
        return _QUOTA_MOD
    existing = sys.modules.get(_QUOTA_MOD_NAME)
    if existing is not None:
        _QUOTA_MOD = existing
        return existing
    q_path = Path(__file__).with_name('antigravity_quota.py').resolve()
    spec = importlib.util.spec_from_file_location(_QUOTA_MOD_NAME, q_path)
    if spec is None or spec.loader is None:
        raise ImportError(f'Unable to load quota module from {q_path}')
    module = importlib.util.module_from_spec(spec)
    sys.modules[_QUOTA_MOD_NAME] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(_QUOTA_MOD_NAME, None)
        raise
    _QUOTA_MOD = module
    return module


def _load_analytics_module():
    global _ANALYTICS_MOD
    if _ANALYTICS_MOD is not None:
        return _ANALYTICS_MOD
    existing = sys.modules.get(_ANALYTICS_MOD_NAME)
    if existing is not None:
        _ANALYTICS_MOD = existing
        return existing
    # Ensure runtime module is loaded first so usage_analytics resolves it cleanly
    _load_runtime_module()
    a_path = Path(__file__).with_name('usage_analytics.py').resolve()
    spec = importlib.util.spec_from_file_location(_ANALYTICS_MOD_NAME, a_path)
    if spec is None or spec.loader is None:
        raise ImportError(f'Unable to load analytics module from {a_path}')
    module = importlib.util.module_from_spec(spec)
    sys.modules[_ANALYTICS_MOD_NAME] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(_ANALYTICS_MOD_NAME, None)
        raise
    _ANALYTICS_MOD = module
    return module


def now_iso():
    return datetime.now(timezone.utc).isoformat()


class ControlError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message
        super().__init__(message)


def _safe_load_yaml(text: str):
    try:
        import hermes_yaml as yaml
        return yaml.safe_load(text)
    except ImportError:
        pass
    try:
        from ruamel.yaml import YAML
        return YAML(typ='safe').load(text)
    except ImportError:
        pass
    import yaml
    return yaml.safe_load(text)


def _compose_yaml(text: str):
    from ruamel.yaml import YAML
    return YAML(typ='safe').compose(text)


class AgyAccounts:
    """Antigravity A/B login slots. Swaps the live token file; never reads or returns its contents."""

    def __init__(
        self,
        root=None,
        live=None,
        backups=None,
        proc=Path('/proc'),
        mode_file=None,
        *,
        hermes_home=None,
        live_home=None,
        agy_bin=None,
    ):
        self.live_home = Path(live_home) if live_home is not None else Path.home()
        h_home = Path(hermes_home) if hermes_home is not None else _default_hermes_home()
        self.hermes_home = h_home
        self.root = Path(root) if root is not None else h_home / 'account-controls' / 'antigravity' / 'accounts'
        self.live = Path(live) if live is not None else self.live_home / '.gemini' / 'antigravity-cli' / 'antigravity-oauth-token'
        self.backups = Path(backups) if backups is not None else h_home / 'account-controls' / 'antigravity' / 'backups'
        self.AGY = agy_bin or os.environ.get('HERMES_AGY_BIN', '').strip() or shutil.which('agy') or str(self.live_home / '.local' / 'bin' / 'agy')
        self.proc = Path(proc)
        self.mode_file = Path(mode_file) if mode_file else self.root.parent / 'mode.json'
        self.fetch = None  # test hook: fetch(home) -> {'windows':..., 'fetched_at':...}
        self.kill = os.kill
        self.backup_limit = AGY_BACKUP_LIMIT

    def slot_home(self, key):
        return self.root / key

    def slot_token(self, key):
        return self.slot_home(key) / '.gemini' / 'antigravity-cli' / 'antigravity-oauth-token'

    def saved(self, key):
        try:
            return self.slot_token(key).is_file() and self.slot_token(key).stat().st_size > 10
        except OSError:
            return False

    def active(self):
        # The live token is refreshed in place by agy, so identity is tracked by marker.
        try:
            value = (self.root / 'active').read_text(encoding='utf-8').strip()
        except OSError:
            return None
        return value if value in AGY_KEYS else None

    def home_for(self, key):
        """Live account reads through the live login; the other through its isolated slot."""
        return self.live_home if key == self.active() else self.slot_home(key)

    def workers_detectable(self) -> bool:
        if os.name == 'nt':
            return False
        try:
            return self.proc.is_dir()
        except OSError:
            return False

    def workers(self):
        pids = []
        if not self.workers_detectable():
            return pids
        try:
            entries = list(self.proc.iterdir())
        except OSError:
            return pids
        my_uid = os.getuid() if hasattr(os, 'getuid') else None
        agy_name = Path(self.AGY).name
        for entry in entries:
            if not entry.name.isdigit():
                continue
            if my_uid is not None:
                try:
                    if entry.stat().st_uid != my_uid:
                        continue
                except OSError:
                    continue
            try:
                argv = (entry / 'cmdline').read_bytes().split(b'\0')
            except OSError:
                continue
            argv = [a.decode('utf-8', 'replace') for a in argv if a]
            # Quota reads (``--print /usage``) are not workers.
            if argv and (argv[0] == self.AGY or Path(argv[0]).name == agy_name) and argv[-1] != '/usage':
                pids.append(int(entry.name))
        return sorted(pids)

    def mode(self):
        try:
            doc = json.loads(self.mode_file.read_text(encoding='utf-8'))
            value = doc.get('mode') if isinstance(doc, dict) else None
            if value in AGY_MODES:
                return value
        except (OSError, ValueError):
            pass
        active = self.active()
        return 'b_first' if active == 'B' else 'a_first'

    def _write_mode(self, mode, ratio=None):
        rt = _load_runtime_module()
        effective_ratio = rt.normalize_pool_ratio(ratio) if ratio is not None else rt.read_pool_ratio(self.hermes_home, 'antigravity-subscription-directsdk')
        self.mode_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.mode_file.with_name(f'{self.mode_file.name}.{os.getpid()}.{threading.get_ident()}.tmp')
        tmp.write_text(json.dumps({'mode': mode, 'ratio': [effective_ratio[0], effective_ratio[1]], 'updated_at': now_iso()}, indent=2) + '\n', encoding='utf-8')
        _safe_chmod(tmp, 0o600)
        os.replace(tmp, self.mode_file)
        if ratio is not None:
            rt.write_pool_ratio(self.hermes_home, 'antigravity-subscription-directsdk', effective_ratio)

    def status(self, *, profile='default'):
        rt = _load_runtime_module()
        active = self.active()
        mode = self.mode()
        strategy = 'round_robin' if mode in ('pool_ab', 'pool_ba') else 'fill_first'
        detectable = self.workers_detectable()
        pool_ratio = list(rt.read_pool_ratio(self.hermes_home, 'antigravity-subscription-directsdk'))
        accounts = [
            {
                'key': k,
                'saved': self.saved(k),
                'live': k == active,
                'role': 'main' if k == 'A' else 'secondary',
            }
            for k in AGY_KEYS
        ]
        revision = hashlib.sha256(json.dumps([active, mode, [a['saved'] for a in accounts]]).encode()).hexdigest()
        warnings = []
        if active is None:
            warnings.append('No live Antigravity account recorded. Choose A or B to set it.')
        elif not self.saved(active):
            warnings.append(f'Live account {active} has no saved login slot.')
        if not detectable:
            warnings.append('Worker detection (/proc) is unavailable on this platform; live token swaps are disabled.')
        return {
            'api_version': 4,
            'profile': profile,
            'active': active,
            'mode': mode,
            'strategy': strategy,
            'pool_ratio': pool_ratio,
            'accounts': accounts,
            'workers_detectable': detectable,
            'workers_running': len(self.workers()) if detectable else 0,
            'revision': revision,
            'fetched_at': now_iso(),
            'warnings': warnings,
            'effect': AGY_EFFECT,
        }

    def _stop_workers(self):
        import signal
        pids = self.workers()
        for pid in pids:
            try:
                self.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        deadline = time.monotonic() + 10
        while self.workers() and time.monotonic() < deadline:
            time.sleep(0.25)
        if self.workers():
            raise ControlError(409, 'Antigravity workers did not stop; nothing was changed.')
        return len(pids)

    def _prune_backups(self):
        limit = max(1, int(getattr(self, 'backup_limit', AGY_BACKUP_LIMIT)))
        try:
            dirs = sorted([d for d in self.backups.iterdir() if d.is_dir()], key=lambda p: p.name)
        except OSError:
            return
        if len(dirs) <= limit:
            return
        for stale_dir in dirs[: len(dirs) - limit]:
            shutil.rmtree(stale_dir, ignore_errors=True)

    def _swap_live_locked(self, key, current, stop_workers):
        if not self.workers_detectable():
            raise ControlError(409, 'Live Antigravity worker detection is unavailable on this host (/proc missing); live token swap refused.')
        stopped = self._stop_workers() if current['workers_running'] else 0
        # Prove the target login answers before touching the live file.
        fetch = self.fetch or _load_quota_module().fetch_antigravity
        try:
            fetch(self.slot_home(key))
        except Exception as exc:
            _log_sanitized_error('antigravity_probe', exc)
            raise ControlError(409, f'Account {key} did not answer a quota check; live account unchanged.') from None
        outgoing = current['active']
        if outgoing and self.live.is_file():
            shutil.copy2(self.live, self.slot_token(outgoing))  # keep its refreshed token
        ts = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
        backup = self.backups / f'{ts}-switch-to-{key}'
        backup.mkdir(parents=True, exist_ok=True)
        _safe_chmod(backup, 0o700)
        if self.live.is_file():
            shutil.copy2(self.live, backup / self.live.name)
        self._prune_backups()
        staged = self.live.with_name(f'{self.live.name}.{os.getpid()}.{threading.get_ident()}.tmp')
        self.live.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.slot_token(key), staged)
        _safe_chmod(staged, 0o600)
        os.replace(staged, self.live)
        marker = self.root / f'active.{os.getpid()}.{threading.get_ident()}.tmp'
        marker.write_text(key + '\n', encoding='utf-8')
        _safe_chmod(marker, 0o600)
        os.replace(marker, self.root / 'active')
        return stopped

    def select(self, key, revision, stop_workers=False):
        if key not in AGY_KEYS:
            raise ControlError(422, 'Unknown Antigravity account.')
        rt = _load_runtime_module()
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            with rt.portable_file_lock(self.root / '.switch.lock', blocking=False):
                current = self.status()
                if current['revision'] != revision:
                    raise ControlError(409, 'Antigravity accounts changed. Refresh and try again.')
                if not self.saved(key):
                    raise ControlError(409, f'Account {key} has no saved login. Sign in to Antigravity slot {key} on this host first.')
                target_mode = 'a_first' if key == 'A' else 'b_first'
                if current['active'] == key:
                    self._write_mode(target_mode)
                    return {**self.status(), 'stopped_workers': 0}
                if not current['workers_detectable']:
                    raise ControlError(409, 'Live Antigravity worker detection is unavailable on this host (/proc missing); live token swap refused.')
                if current['workers_running'] and not stop_workers:
                    raise ControlError(409, f"{current['workers_running']} Antigravity worker(s) running. Stop them first or wait until they finish.")
                stopped = self._swap_live_locked(key, current, stop_workers)
                self._write_mode(target_mode)
                result = self.status()
                if result['active'] != key:
                    raise ControlError(503, 'Switch did not verify; inspect the backup before retrying.')
                return {**result, 'stopped_workers': stopped}
        except (BlockingIOError, TimeoutError):
            raise ControlError(409, 'Another Antigravity account switch is running.') from None

    def apply_mode(self, mode, revision, stop_workers=False, *, pool_ratio=None):
        if mode not in AGY_MODES:
            raise ControlError(422, 'Unknown Antigravity routing mode.')
        rt = _load_runtime_module()
        if pool_ratio is not None:
            try:
                rt.normalize_pool_ratio(pool_ratio)
            except ValueError as err:
                raise ControlError(422, str(err)) from None
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            with rt.portable_file_lock(self.root / '.switch.lock', blocking=False):
                current = self.status()
                if current['revision'] != revision:
                    raise ControlError(409, 'Antigravity accounts changed. Refresh and try again.')
                if mode in ('pool_ab', 'pool_ba'):
                    for k in AGY_KEYS:
                        if not self.saved(k):
                            raise ControlError(409, f'Account {k} has no saved login. Sign in to Antigravity slot {k} on this host first.')
                    self._write_mode(mode, ratio=pool_ratio)
                    return {**self.status(), 'stopped_workers': 0, 'live_swapped': False}
                target = 'A' if mode == 'a_first' else 'B'
                if not self.saved(target):
                    raise ControlError(409, f'Account {target} has no saved login. Sign in to Antigravity slot {target} on this host first.')
                if current['active'] == target:
                    self._write_mode(mode, ratio=pool_ratio)
                    return {**self.status(), 'stopped_workers': 0, 'live_swapped': False}
                if not current['workers_detectable']:
                    raise ControlError(409, 'Live Antigravity worker detection is unavailable on this host (/proc missing); live token swap refused.')
                if current['workers_running'] and not stop_workers:
                    fetch = self.fetch or _load_quota_module().fetch_antigravity
                    try:
                        fetch(self.slot_home(target))
                    except Exception as exc:
                        _log_sanitized_error('antigravity_mode_probe', exc)
                        raise ControlError(409, f'Account {target} did not answer a quota check; mode unchanged.') from None
                    self._write_mode(mode, ratio=pool_ratio)
                    return {**self.status(), 'stopped_workers': 0, 'live_swapped': False}
                stopped = self._swap_live_locked(target, current, stop_workers)
                self._write_mode(mode, ratio=pool_ratio)
                result = self.status()
                if result['active'] != target:
                    raise ControlError(503, 'Switch did not verify; inspect the backup before retrying.')
                return {**result, 'stopped_workers': stopped, 'live_swapped': True}
        except (BlockingIOError, TimeoutError):
            raise ControlError(409, 'Another Antigravity account switch is running.') from None


def account_identity(row):
    token = str(row.get('access_token') or '')
    try:
        from agent.account_usage import _codex_snapshot_identity
        identity = _codex_snapshot_identity(token)
    except Exception:
        identity = None
    return identity or ('credential:' + hashlib.sha256(token.encode()).hexdigest()[:32])


def account_principal(row):
    rt = _load_runtime_module()
    principal = rt.codex_principal(row)
    if principal is not None:
        return principal
    try:
        from agent.credential_pool import _codex_principal_identity
        return _codex_principal_identity(row.get('access_token'))
    except Exception:
        return None


def account_warnings(rows):
    rt = _load_runtime_module()
    deduped = rt.dedupe_codex_rows(rows)
    if deduped['invalid_rows']:
        return ['Missing credentials or invalid credential entries; routing changes are blocked.']
    raw_ids = [r.get('id') for r in rows if isinstance(r, dict)]
    if not all(isinstance(i, str) and i for i in raw_ids) or len(set(raw_ids)) != len(raw_ids):
        return ['Duplicate or invalid credential identifiers; routing changes are blocked.']
    if deduped['duplicate_known_collision']:
        return ['Missing credentials or confirmed duplicate accounts; routing changes are blocked.']
    canonical = deduped['canonical']
    tokens = [str(item['row'].get('access_token') or '') for item in canonical]
    if not all(tokens) or len(set(tokens)) != len(tokens):
        return ['Missing credentials or confirmed duplicate accounts; routing changes are blocked.']
    principals = [account_principal(item['row']) for item in canonical]
    non_none_principals = [p for p in principals if p is not None]
    if len(set(non_none_principals)) != len(non_none_principals):
        return ['Missing credentials or confirmed duplicate accounts; routing changes are blocked.']
    return []


def _locate_strategy_patch(text: str) -> dict:
    """Read-only preflight analysis of config.yaml for openai-codex strategy update.

    Returns a plan dict: {'action': 'replace_scalar'|'insert_key'|'append_block', ...}
    or raises ControlError(409, ...) if the existing YAML uses anchored/aliased/flow-style
    structures that cannot be safely patched without rewriting the file.
    """
    if not text.strip():
        return {'action': 'append_block'}
    try:
        root = _compose_yaml(text)
    except Exception:
        raise ControlError(409, 'config.yaml could not be parsed safely; fix YAML syntax before changing routing.') from None
    if root is None:
        return {'action': 'append_block'}
    from ruamel.yaml.nodes import MappingNode, ScalarNode
    if not isinstance(root, MappingNode):
        raise ControlError(409, 'config.yaml root must be a YAML mapping.')

    def _find_mapping_entry(node: MappingNode, key: str):
        for k_node, v_node in node.value:
            if isinstance(k_node, ScalarNode) and k_node.value == key:
                return k_node, v_node
        return None, None

    strat_key, strat_node = _find_mapping_entry(root, 'credential_pool_strategies')
    if strat_node is None:
        return {'action': 'append_block'}
    if getattr(strat_node, 'anchor', None) or getattr(strat_node, 'flow_style', False):
        raise ControlError(409, 'Anchored, aliased or flow-style strategies require native configuration first.')
    if not isinstance(strat_node, MappingNode):
        # Empty `credential_pool_strategies:` (null scalar) can safely become a mapping.
        if isinstance(strat_node, ScalarNode) and strat_node.tag == 'tag:yaml.org,2002:null':
            line_end = text.find('\n', strat_key.end_mark.index)
            insert_char = len(text) if line_end == -1 else line_end + 1
            key_line_start = text.rfind('\n', 0, strat_key.start_mark.index) + 1
            base_indent = len(text[key_line_start:strat_key.start_mark.index])
            return {
                'action': 'insert_key',
                'insert_byte': len(text[:insert_char].encode('utf-8')),
                'needs_leading_newline': line_end == -1,
                'indent': ' ' * (base_indent + 2),
            }
        raise ControlError(409, 'credential_pool_strategies must be a YAML mapping.')

    codex_key, scalar = _find_mapping_entry(strat_node, 'openai-codex')
    if scalar is None:
        # Insert right after the last entry in credential_pool_strategies.
        if strat_node.value:
            first_k = strat_node.value[0][0]
            first_line_start = text.rfind('\n', 0, first_k.start_mark.index) + 1
            child_indent = text[first_line_start:first_k.start_mark.index]
            if not child_indent or any(ch not in (' ', '\t') for ch in child_indent):
                child_indent = '  '
            last_v = strat_node.value[-1][1]
            line_end = text.find('\n', last_v.end_mark.index)
            insert_char = len(text) if line_end == -1 else line_end + 1
            return {
                'action': 'insert_key',
                'insert_byte': len(text[:insert_char].encode('utf-8')),
                'needs_leading_newline': line_end == -1,
                'indent': child_indent,
            }
        line_end = text.find('\n', strat_key.end_mark.index)
        insert_char = len(text) if line_end == -1 else line_end + 1
        return {
            'action': 'insert_key',
            'insert_byte': len(text[:insert_char].encode('utf-8')),
            'needs_leading_newline': line_end == -1,
            'indent': '  ',
        }

    if getattr(scalar, 'anchor', None) or not isinstance(scalar, ScalarNode):
        raise ControlError(409, 'Anchored, aliased or flow-style strategies require native configuration first.')
    line_start = text.rfind('\n', 0, scalar.start_mark.index) + 1
    prefix = text[line_start:scalar.start_mark.index]
    if not re.fullmatch(r'''[ \t]*(?:openai-codex|'openai-codex'|"openai-codex")[ \t]*:[ \t]*''', prefix):
        raise ControlError(409, 'Anchored, aliased or flow-style strategies require native configuration first.')
    if scalar.tag != 'tag:yaml.org,2002:str' or '\n' in text[scalar.start_mark.index:scalar.end_mark.index]:
        raise ControlError(409, 'Strategy must be an existing single-line YAML scalar.')
    start = len(text[:scalar.start_mark.index].encode('utf-8'))
    end = len(text[:scalar.end_mark.index].encode('utf-8'))
    return {'action': 'replace_scalar', 'start': start, 'end': end}


def _render_strategy_bytes(original: bytes, plan: dict, strategy: str) -> tuple[bytes, bool, int, int]:
    """Compute new config bytes. Returns (intended_bytes, can_pwrite_in_place, start, end)."""
    replacement = strategy.encode('ascii')
    action = plan['action']
    if action == 'replace_scalar':
        start = plan['start']
        end = plan['end']
        while end < len(original) and original[end:end + 1] in (b' ', b'\t'):
            end += 1
        if len(replacement) <= end - start:
            padded = replacement.ljust(end - start, b' ')
            return original[:start] + padded + original[end:], True, start, end
        return original[:start] + replacement + original[end:], False, start, end
    if action == 'insert_key':
        pos = plan['insert_byte']
        prefix = b'\n' if plan.get('needs_leading_newline') else b''
        line = prefix + f"{plan['indent']}openai-codex: {strategy}\n".encode('utf-8')
        return original[:pos] + line + original[pos:], False, pos, pos
    # append_block
    sep = b'' if (not original or original.endswith(b'\n')) else b'\n'
    block = sep + f'credential_pool_strategies:\n  openai-codex: {strategy}\n'.encode('utf-8')
    return original + block, False, len(original), len(original)


def _mode_name_for(strategy: str, primary_key: str) -> str:
    k = str(primary_key or '').upper()
    if strategy == 'round_robin':
        if k == 'A':
            return 'pool_ab'
        if k == 'B':
            return 'pool_ba'
        return f'pool_{k.lower()}'
    if strategy == 'fill_first':
        return f'{k.lower()}_first'
    return 'other'


class AccountController:
    def __init__(self, home=None, *, require_default=False, default_claude_dir=None):
        self._fixed_home = Path(home) if home is not None else None
        self.require_default = require_default
        self.default_claude_dir = Path(default_claude_dir) if default_claude_dir is not None else None
        self.fetch_usage = None
        self.fetch_antigravity = None
        self._custom_agy = None
        self._agy_by_home = {}
        self._custom_codex_cli_homes = None
        self._usage_caches = {}
        self._usage_lock = threading.Lock()

    @property
    def home(self) -> Path:
        if self._fixed_home is not None:
            return self._fixed_home
        return _default_hermes_home()

    @home.setter
    def home(self, value):
        self._fixed_home = Path(value) if value is not None else None

    @property
    def agy(self) -> AgyAccounts:
        if self._custom_agy is not None:
            return self._custom_agy
        key = str(self.home.resolve())
        inst = self._agy_by_home.get(key)
        if inst is None:
            inst = AgyAccounts(hermes_home=self.home)
            self._agy_by_home[key] = inst
        return inst

    @agy.setter
    def agy(self, value):
        self._custom_agy = value

    @property
    def codex_cli_homes(self):
        if self._custom_codex_cli_homes is not None:
            return self._custom_codex_cli_homes
        return {
            'A': Path(os.environ.get('HERMES_CODEX_CLI_A_HOME', str(Path.home() / '.codex'))),
            'B': Path(os.environ.get('HERMES_CODEX_CLI_B_HOME', str(self.home / 'account-controls' / 'codex-cli' / 'B'))),
        }

    @codex_cli_homes.setter
    def codex_cli_homes(self, value):
        self._custom_codex_cli_homes = value

    @property
    def _usage_cache(self):
        return self._usage_caches.get(str(self.home.resolve()))

    @_usage_cache.setter
    def _usage_cache(self, value):
        key = str(self.home.resolve())
        if value is None:
            self._usage_caches.pop(key, None)
        else:
            self._usage_caches[key] = value

    def _profile_name(self) -> str:
        try:
            from hermes_cli.web_server_profiles import serving_profile_name
            name = serving_profile_name()
            if isinstance(name, str) and name.strip():
                return name.strip()
        except Exception:
            pass
        return 'default'

    def antigravity_status(self):
        self._check_scope()
        return self.agy.status(profile=self._profile_name())

    def antigravity_select(self, key, revision, stop_workers=False):
        self._check_scope()
        result = self.agy.select(key, revision, stop_workers)
        result['profile'] = self._profile_name()
        if self._usage_cache:  # the live alias now points at a different account
            self._usage_cache.get('entries', {}).pop('antigravity', None)
        return result

    def antigravity_mode(self, mode, revision, stop_workers=False, *, pool_ratio=None):
        self._check_scope()
        result = self.agy.apply_mode(mode, revision, stop_workers, pool_ratio=pool_ratio)
        result['profile'] = self._profile_name()
        if self._usage_cache and result.get('live_swapped'):
            self._usage_cache.get('entries', {}).pop('antigravity', None)
        return result

    def usage(self, account=None, refresh=False):
        result = self._usage(account, refresh)
        if account is None:
            # Legacy alias for older UIs: the live account's row, no extra fetch.
            live = self.agy.active()
            row = next((r for r in result['accounts'] if live and r['key'] == f'antigravity-{live}'), None)
            if row:
                result['accounts'].append({**deepcopy(row), 'key': 'antigravity', 'label': 'Antigravity subscription (Google account)'})
        return result

    def _usage(self, account=None, refresh=False):
        if not self._usage_lock.acquire(timeout=2):
            raise ControlError(503, 'Usage refresh already running; retry shortly.')
        try:
            fetch = self.fetch_usage
            if fetch is None:
                try:
                    from agent.account_usage import fetch_account_usage
                    fetch = fetch_account_usage
                except Exception:
                    fetch = None
            _, auth, rows = self._read()
            rt = _load_runtime_module()
            deduped = rt.dedupe_codex_rows(rows)
            expected_items = deduped['canonical']
            expected = [item['row'] for item in expected_items]
            codex_keys = sorted(item['key'] for item in expected_items)

            # Auto-discover installed Hermes subscription plugins & linked providers.
            installed_plugins = rt.discover_installed_provider_plugins()
            plugin_by_name = {p['provider']: p for p in installed_plugins}
            pool_map = auth.get('credential_pool') if isinstance(auth.get('credential_pool'), dict) else {}
            claude_pool_rows = pool_map.get('claude-subscription-directsdk-experimental')
            claude_linked = bool(
                rt.discover_claude_accounts(self.home, default_claude_dir=self.default_claude_dir)
                or (isinstance(claude_pool_rows, list) and claude_pool_rows)
                or 'claude-subscription-directsdk-experimental' in plugin_by_name
            )
            claude_uses_setup_token = rt._claude_pool_has_setup_token(auth)
            agy_linked = any(self.agy.saved(k) for k in AGY_KEYS)
            dynamic_usage_keys = list(codex_keys)
            if claude_linked:
                dynamic_usage_keys.append('claude')
            if agy_linked:
                for k in AGY_KEYS:
                    dynamic_usage_keys.append(f'antigravity-{k}')
            # Extra user-installed Hermes provider plugins with fetch_account_usage hooks
            # (plus antigravity-subscription-directsdk if installed without multi-slot dirs)
            extra_plugin_map: dict[str, dict[str, Any]] = {}
            for pmeta in installed_plugins:
                slug = pmeta['provider']
                if not pmeta.get('has_usage_hook'):
                    continue
                if slug == 'claude-subscription-directsdk-experimental':
                    continue
                if slug == 'antigravity-subscription-directsdk' and agy_linked:
                    continue
                extra_plugin_map[slug] = pmeta
                dynamic_usage_keys.append(slug)
            for pool_prov, pool_rows in sorted(pool_map.items()):
                if pool_prov in ('openai-codex', 'claude-subscription-directsdk-experimental') or pool_prov in extra_plugin_map:
                    continue
                if isinstance(pool_rows, list) and pool_rows and pool_prov in ('anthropic', 'openrouter'):
                    extra_plugin_map[pool_prov] = {'provider': pool_prov, 'label': pool_prov, 'has_usage_hook': True}
                    dynamic_usage_keys.append(pool_prov)

            valid_targets = set(TARGET_KEYS) | set(dynamic_usage_keys) | set(extra_plugin_map.keys())
            if account is not None and account not in valid_targets:
                raise ControlError(422, 'Unknown account.')

            def generation(items):
                return hashlib.sha256(
                    json.dumps(
                        sorted((item['key'], item['row'].get('id'), item['row'].get('label'),
                                item['row'].get('access_token')) for item in items)
                    ).encode()
                ).hexdigest()

            fingerprint = generation(expected_items)
            cache = self._usage_cache or {}
            # Keep independently fetched accounts; invalidate Codex entries on any
            # credential/label change without discarding unrelated provider/plugin entries.
            entries = dict(cache.get('entries', {}))
            if cache.get('fingerprint') != fingerprint:
                entries = {k: v for k, v in entries.items() if k == 'claude' or k.startswith('antigravity') or k in extra_plugin_map}
            targets = [account] if account else dynamic_usage_keys
            output = []
            live = self.agy.active()
            for key in targets:
                is_agy = key == 'antigravity' or key.startswith('antigravity-')
                is_extra_plugin = key in extra_plugin_map
                # 'antigravity' (legacy) = the live account.
                agy_key = (live if key == 'antigravity' else key.split('-', 1)[1]) if is_agy else None
                item_match = next((it for it in expected_items if it['key'] == key), None) if not is_agy and key != 'claude' and not is_extra_plugin else None
                row = item_match['row'] if item_match else None
                label = (
                    row['label'] if row else (
                        (plugin_by_name.get('claude-subscription-directsdk-experimental') or {}).get('label') or 'Claude subscription' if key == 'claude' else
                        extra_plugin_map[key]['label'] if is_extra_plugin else
                        'Antigravity subscription (Google account)' if key == 'antigravity' else
                        f"Antigravity {agy_key} ({'main' if agy_key == 'A' else 'secondary'}){' · live' if agy_key == live else ''}" if is_agy else key
                    )
                )
                provider = (
                    'antigravity-subscription' if is_agy else
                    'claude-subscription-directsdk-experimental' if key == 'claude' else
                    key if is_extra_plugin else
                    'openai-codex'
                )
                if is_agy and (agy_key is None or not self.agy.saved(agy_key)):
                    item = {
                        'key': key,
                        'label': label,
                        'available': False,
                        'plan': None,
                        'windows': [],
                        'agy_account': agy_key,
                        'live': False,
                        'unavailable_reason': 'No live Antigravity account recorded.' if agy_key is None else f'No saved login for Antigravity {agy_key}. Sign in to slot {agy_key} on this host first.',
                        'fetched_at': now_iso(),
                        'cache_age_seconds': 0,
                        'refresh_coalesced': False,
                    }
                    output.append(item)
                    continue
                token = row.get('access_token') if row else None
                identity = account_identity(row) if row else None
                cache_key = f'antigravity-{agy_key}' if is_agy else key
                identity_fields = {'key': key, 'label': label, 'agy_account': agy_key, 'live': agy_key == live} if is_agy else ({'provider': provider} if is_extra_plugin else {})
                previous = entries.get(cache_key)
                age = max(0, time.monotonic() - previous[0]) if previous else None
                coalesced = bool(refresh and previous and age < 5)
                if previous and (coalesced or (not refresh and age < 30)):
                    item = deepcopy(previous[1])
                    item.update(cache_age_seconds=age, refresh_coalesced=coalesced, **identity_fields)
                    output.append(item)
                    continue
                snapshot = None
                agy_safe_reason = None
                try:
                    duplicate = row and any(
                        other is not row and (
                            other.get('access_token') == token
                            or (account_principal(row) is not None and account_principal(row) == account_principal(other))
                        )
                        for other in expected
                    )
                    if is_agy:
                        home = self.agy.home_for(agy_key)
                        result = (self.fetch_antigravity or _load_quota_module().fetch_antigravity)(home)
                        snapshot = {'available': True, 'plan': None, **result}
                    elif provider == 'openai-codex':
                        if token and not duplicate and callable(fetch):
                            snapshot = fetch(provider, api_key=token, read_only=True, identity_id=identity)
                    else:
                        if callable(fetch):
                            snapshot = fetch(provider, read_only=True)
                except Exception as exc:
                    _log_sanitized_error(f'usage_fetch:{key}', exc)
                    if is_agy and isinstance(getattr(exc, 'safe_reason', None), str) and exc.safe_reason.strip():
                        agy_safe_reason = exc.safe_reason.strip()
                windows = []
                if snapshot:
                    for window in (snapshot['windows'] if is_agy else snapshot.windows):
                        if is_agy:
                            windows.append(dict(window))
                            continue
                        percent = window.used_percent
                        if isinstance(percent, bool) or not isinstance(percent, (int, float)) or not math.isfinite(percent) or not 0 <= percent <= 100:
                            percent = None
                        reset_dt = getattr(window, 'reset_at', None) or getattr(window, 'resets_at', None)
                        windows.append({
                            'label': window.label,
                            'used_percent': percent,
                            'estimated_limit_at': _load_analytics_module().limit_forecast(window.label, percent, reset_dt),
                            'resets_at': reset_dt.isoformat() if hasattr(reset_dt, 'isoformat') else (reset_dt if isinstance(reset_dt, str) else None),
                            'scope': getattr(window, 'scope', 'account'),
                        })
                snap_reason = None if is_agy or not snapshot else getattr(snapshot, 'unavailable_reason', None)
                if isinstance(snap_reason, str) and snap_reason.strip():
                    snap_reason = snap_reason.strip()[:240]
                else:
                    snap_reason = None
                if key == 'claude' and claude_uses_setup_token and snap_reason and 'no claude subscription login found' in snap_reason.lower():
                    snap_reason = "Claude setup-token (CLAUDE_CODE_OAUTH_TOKEN) does not expose plan limits. Run 'claude auth login' on this host to view live Claude limits."
                reason = (
                    agy_safe_reason or 'Antigravity subscription quota unavailable; latest attempt failed. No previous quota is presented as current.'
                    if is_agy
                    else snap_reason or 'Usage unavailable; login may need renewal or the provider may not expose limits.'
                )
                available = bool(snapshot and (snapshot['available'] if is_agy else snapshot.available))
                details = [] if is_agy or not snapshot else [str(d) for d in (getattr(snapshot, 'details', None) or ()) if d]
                item = {
                    'key': key,
                    'label': label,
                    'available': available,
                    'plan': None if is_agy else snapshot.plan if snapshot else None,
                    'windows': windows,
                    'details': details,
                    'unavailable_reason': None if available else reason,
                    'fetched_at': snapshot['fetched_at'] if is_agy and snapshot else snapshot.fetched_at.isoformat() if snapshot else now_iso(),
                    **identity_fields,
                }
                entries[cache_key] = (time.monotonic(), item)
                delivered = deepcopy(item)
                delivered.update(cache_age_seconds=0, refresh_coalesced=False)
                output.append(delivered)
            _, _, latest = self._read()
            latest_expected = rt.dedupe_codex_rows(latest)['canonical']
            if generation(latest_expected) != fingerprint:
                raise ControlError(409, 'Accounts changed during usage fetch; refresh again.')
            self._usage_cache = {'fingerprint': fingerprint, 'entries': entries}
            return {'fetched_at': now_iso(), 'accounts': output}
        finally:
            self._usage_lock.release()

    def _check_scope(self):
        if self.require_default:
            try:
                from hermes_constants import get_default_hermes_root, get_hermes_home
                default_root = Path(get_default_hermes_root()).resolve()
                active_home = Path(get_hermes_home()).resolve()
            except ImportError:
                rt = _load_runtime_module()
                default_root = rt.root_hermes_home().resolve()
                active_home = rt.default_hermes_home().resolve()
            if self.home.resolve() != default_root or active_home != self.home.resolve():
                raise ControlError(403, 'This panel controls the default profile only.')

    def _read(self):
        self._check_scope()
        config_path = self.home / 'config.yaml'
        config = _safe_load_yaml(config_path.read_text(encoding='utf-8')) if config_path.exists() else {}
        config = config or {}
        auth_path = self.home / 'auth.json'
        auth = json.loads(auth_path.read_text(encoding='utf-8')) if auth_path.exists() else {}
        rows = auth.get('credential_pool', {}).get('openai-codex', [])
        if not isinstance(rows, list) or not isinstance(config, dict):
            raise ControlError(503, 'Invalid local account store.')
        return config, auth, rows

    def _preflight_strategy_patch(self) -> dict:
        path = self.home / 'config.yaml'
        if not path.exists():
            return {'action': 'append_block'}
        if os.name != 'nt' and path.is_symlink():
            raise ControlError(409, 'Refusing to patch symlinked config.yaml.')
        try:
            text = path.read_text(encoding='utf-8')
        except OSError:
            raise ControlError(503, 'Unable to read config.yaml before routing update.') from None
        return _locate_strategy_patch(text)

    def _patch_strategy(self, strategy: str):
        """Change only the openai-codex strategy scalar (or insert minimal key when absent).

        On POSIX: uses in-place pwrite when the existing scalar width fits, and atomic
        same-directory temp-file replacement when growing or inserting. Concurrent native
        replacements on another inode are detected, never overwritten.
        On non-POSIX (Windows): uses portable_file_lock + atomic temp-file replacement.
        """
        path = self.home / 'config.yaml'
        rt = _load_runtime_module()

        use_posix_fastpath = (
            os.name != 'nt'
            and hasattr(os, 'pread')
            and hasattr(os, 'pwrite')
            and hasattr(os, 'O_NOFOLLOW')
            and path.exists()
        )

        if not use_posix_fastpath:
            path.parent.mkdir(parents=True, exist_ok=True)
            with rt.portable_file_lock(path.parent / '.config.yaml.lock', timeout=5.0):
                original = path.read_bytes() if path.exists() else b''
                text = original.decode('utf-8')
                plan = _locate_strategy_patch(text)
                intended, _, _, _ = _render_strategy_bytes(original, plan, strategy)
                mode_bits = 0o600
                if path.exists() and os.name != 'nt':
                    try:
                        mode_bits = stat.S_IMODE(path.stat().st_mode) or 0o600
                    except OSError:
                        mode_bits = 0o600
                tmp = path.with_name(f'{path.name}.accounts-limits.{os.getpid()}.{threading.get_ident()}.tmp')
                try:
                    with open(tmp, 'wb') as handle:
                        handle.write(intended)
                        handle.flush()
                        os.fsync(handle.fileno())
                    _safe_chmod(tmp, mode_bits)
                    os.replace(tmp, path)
                except Exception:
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
                    raise
            return

        import fcntl
        fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            st = os.fstat(fd)
            original = os.pread(fd, st.st_size, 0)
            text = original.decode('utf-8')
            plan = _locate_strategy_patch(text)
            intended, can_pwrite, start, end = _render_strategy_bytes(original, plan, strategy)
            identity = lambda s: (s.st_dev, s.st_ino)
            if not stat.S_ISREG(st.st_mode) or identity(os.stat(path)) != identity(st) or os.pread(fd, len(original) + 1, 0) != original:
                raise ControlError(409, 'Configuration changed before strategy update.')
            if can_pwrite:
                padded = intended[start:end]
                if os.pwrite(fd, padded, start) != len(padded):
                    raise ControlError(503, 'Short strategy write; recovery review required.')
                os.fsync(fd)
                if identity(os.stat(path)) != identity(st) or os.pread(fd, len(intended) + 1, 0) != intended:
                    raise ControlError(409, 'Concurrent configuration replacement detected; recovery review required.')
            else:
                tmp = path.with_name(f'{path.name}.accounts-limits.{os.getpid()}.{threading.get_ident()}.tmp')
                tmp_fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IMODE(st.st_mode) or 0o600)
                try:
                    written = 0
                    while written < len(intended):
                        n = os.write(tmp_fd, intended[written:])
                        if n <= 0:
                            raise ControlError(503, 'Short strategy write; recovery review required.')
                        written += n
                    os.fsync(tmp_fd)
                    os.close(tmp_fd)
                    tmp_fd = -1
                    _safe_chmod(tmp, stat.S_IMODE(st.st_mode) or 0o600)
                    if identity(os.stat(path)) != identity(st) or os.pread(fd, len(original) + 1, 0) != original:
                        raise ControlError(409, 'Concurrent configuration replacement detected; recovery review required.')
                    os.replace(tmp, path)
                except Exception:
                    if tmp_fd >= 0:
                        try:
                            os.close(tmp_fd)
                        except OSError:
                            pass
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
                    raise
                if path.read_bytes() != intended:
                    raise ControlError(409, 'Concurrent configuration replacement detected; recovery review required.')
        finally:
            os.close(fd)

    def _auth_lock_and_save(self):
        try:
            from hermes_cli.auth import _auth_store_lock, _save_auth_store
            return _auth_store_lock, _save_auth_store
        except ImportError:
            rt = _load_runtime_module()

            def _fallback_lock(*, target_path):
                return rt.portable_file_lock(Path(target_path).with_suffix('.lock'), timeout=5.0)

            def _fallback_save(auth_doc, *, target_path):
                if isinstance(auth_doc, dict):
                    auth_doc['updated_at'] = now_iso()
                rt._write_json_atomic(Path(target_path), auth_doc)

            return _fallback_lock, _fallback_save

    def _resolve_requested_mode(
        self,
        canonical: list[dict],
        *,
        mode: str | None = None,
        strategy: str | None = None,
        primary: str | None = None,
    ) -> tuple[str, str, str, str]:
        """Return (strategy, primary_key, primary_id, mode_label_key)."""
        legacy_modes = {
            'a_first': ('fill_first', 'A'),
            'b_first': ('fill_first', 'B'),
            'pool_ab': ('round_robin', 'A'),
            'pool_ba': ('round_robin', 'B'),
        }
        if strategy is not None:
            if strategy not in ('fill_first', 'round_robin'):
                raise ControlError(422, 'Unknown routing strategy.')
            target_primary = (primary or '').strip()
            if not target_primary:
                raise ControlError(422, 'Primary account key or id is required when strategy is specified.')
            match = next(
                (item for item in canonical if item['key'].upper() == target_primary.upper() or str(item['row'].get('id') or '') == target_primary),
                None,
            )
            if match is None:
                raise ControlError(422, f'Unknown primary Codex account: {target_primary}')
            pkey = match['key']
            pid = str(match['row'].get('id') or '')
            return strategy, pkey, pid, _mode_name_for(strategy, pkey)

        if not isinstance(mode, str) or not mode:
            raise ControlError(422, 'Unknown routing mode.')
        if mode in legacy_modes:
            strat, pkey = legacy_modes[mode]
        elif mode.endswith('_first') and len(mode) == 7 and mode[0].isalpha():
            strat, pkey = 'fill_first', mode[0].upper()
        elif mode.startswith('pool_') and len(mode) == 6 and mode[5].isalpha():
            strat, pkey = 'round_robin', mode[5].upper()
        else:
            raise ControlError(422, 'Unknown routing mode.')
        match = next((item for item in canonical if item['key'] == pkey), None)
        if match is None:
            raise ControlError(422, f'Unknown primary Codex account: {pkey}')
        pid = str(match['row'].get('id') or '')
        return strat, pkey, pid, _mode_name_for(strat, pkey)

    def apply_mode(self, mode=None, revision='', *, strategy=None, primary=None, pool_ratio=None):
        # Fast validation for obviously invalid legacy modes before touching locks.
        if strategy is None and mode not in ('a_first', 'b_first', 'pool_ab', 'pool_ba'):
            if not (isinstance(mode, str) and ((mode.endswith('_first') and len(mode) == 7 and mode[0].isalpha()) or (mode.startswith('pool_') and len(mode) == 6 and mode[5].isalpha()))):
                raise ControlError(422, 'Unknown routing mode.')
        self._check_scope()
        _auth_store_lock, _save_auth_store = self._auth_lock_and_save()
        rt = _load_runtime_module()
        if pool_ratio is not None:
            try:
                rt.normalize_pool_ratio(pool_ratio)
            except ValueError as err:
                raise ControlError(422, str(err)) from None
        marker = self.home / 'accounts-limits.pending.json'
        with _auth_store_lock(target_path=self.home / 'auth.json'):
            current = self.status()
            if current['warnings']:
                raise ControlError(409, 'Resolve account-store warnings before changing routing.')
            if current['revision'] != revision:
                raise ControlError(409, 'Account order changed. Refresh and try again.')
            _, auth, rows = self._read()
            deduped = rt.dedupe_codex_rows(rows)
            if len(deduped['canonical']) < 2:
                raise ControlError(409, 'At least two distinct Codex accounts are required to change routing mode.')
            resolved_strategy, first, primary_id, resolved_mode = self._resolve_requested_mode(
                deduped['canonical'],
                mode=mode,
                strategy=strategy,
                primary=primary,
            )
            # Read-only preflight BEFORE creating recovery marker or mutating auth.json.
            self._preflight_strategy_patch()

            canonical_items = sorted(
                deduped['canonical'],
                key=lambda item: (item['key'] != first, item['key']),
            )
            canonical_ids = {item['row']['id'] for item in canonical_items}
            duplicate_rows = [r for r in rows if r.get('id') not in canonical_ids]
            previous = [(r['id'], r.get('priority', 0)) for r in rows]
            for index, item in enumerate(canonical_items):
                item['row']['priority'] = index
            for dup_idx, dup_row in enumerate(duplicate_rows):
                dup_row['priority'] = 100 + dup_idx

            # Journal contains metadata only, never tokens. An interrupted two-file
            # write is detected and blocks further edits rather than claiming atomicity.
            fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump(
                    {
                        'mode': resolved_mode,
                        'strategy': resolved_strategy,
                        'primary': first,
                        'primary_id': primary_id,
                        'old_strategy': current['strategy'],
                        'old_priorities': previous,
                        'created_at': now_iso(),
                    },
                    stream,
                )
                stream.flush()
                os.fsync(stream.fileno())
            try:
                _save_auth_store(auth, target_path=self.home / 'auth.json')
                self._patch_strategy(resolved_strategy)
                rt.write_codex_mode(self.home, resolved_mode, primary_id=primary_id, ratio=pool_ratio)
                verified_config, _, verified_rows = self._read()
                verified_canonical = rt.dedupe_codex_rows(verified_rows)['canonical']
                if (
                    verified_config.get('credential_pool_strategies', {}).get('openai-codex') != resolved_strategy
                    or not verified_canonical
                    or verified_canonical[0]['key'] != first
                ):
                    raise ControlError(409, 'Intended routing fields did not verify.')
            except Exception as exc:
                err_id = _log_sanitized_error('apply_mode', exc)
                raise ControlError(503, f'Routing update incomplete (ref {err_id}); recovery marker retained. Use POST /recover or inspect accounts-limits.pending.json.') from None
            try:
                result = self.status(ignore_pending=True)
                if result['mode'] != resolved_mode:
                    raise ControlError(409, 'Concurrent selection changed the order.')
                marker.unlink()
            except Exception as exc:
                err_id = _log_sanitized_error('apply_mode_verify', exc)
                raise ControlError(503, f'Routing update verification or cleanup failed (ref {err_id}); recovery marker retained.') from None
            return result

    def recover_pending(self):
        """Restore old_priorities (and old_strategy if valid) from accounts-limits.pending.json and remove the marker."""
        self._check_scope()
        _auth_store_lock, _save_auth_store = self._auth_lock_and_save()
        marker = self.home / 'accounts-limits.pending.json'
        with _auth_store_lock(target_path=self.home / 'auth.json'):
            if not marker.exists():
                raise ControlError(404, 'No recovery marker found.')
            try:
                doc = json.loads(marker.read_text(encoding='utf-8'))
                if not isinstance(doc, dict):
                    doc = {}
            except (OSError, ValueError):
                doc = {}
            old_priorities = doc.get('old_priorities')
            if isinstance(old_priorities, list) and old_priorities:
                _, auth, rows = self._read()
                prio_map = {str(item[0]): item[1] for item in old_priorities if isinstance(item, (list, tuple)) and len(item) == 2}
                changed = False
                for row in rows:
                    rid = str(row.get('id') or '')
                    if rid in prio_map:
                        row['priority'] = prio_map[rid]
                        changed = True
                if changed:
                    _save_auth_store(auth, target_path=self.home / 'auth.json')
            old_strategy = doc.get('old_strategy')
            if old_strategy in ('fill_first', 'round_robin'):
                try:
                    self._preflight_strategy_patch()
                    self._patch_strategy(old_strategy)
                except ControlError:
                    pass  # Keep restored priorities and remove marker even if config.yaml was manually edited.
            marker.unlink()
            return self.status()

    def status(self, *, ignore_pending=False):
        config, _, rows = self._read()
        rt = _load_runtime_module()
        strategy = config.get('credential_pool_strategies', {}).get('openai-codex', 'fill_first')
        deduped = rt.dedupe_codex_rows(rows)
        canonical = deduped['canonical']
        ordered_all = sorted(rows, key=lambda r: (r.get('priority', 0), str(r.get('id') or '')))
        keys = [item['key'] for item in canonical]
        warnings = account_warnings(rows)
        has_pending = (self.home / 'accounts-limits.pending.json').exists()
        if not ignore_pending and has_pending:
            warnings.append('Incomplete previous routing update detected. Review or recover the pending marker before making further changes.')
        mode = 'other'
        can_switch_mode = False
        primary_key = keys[0] if keys else None
        primary_id = canonical[0]['row'].get('id') if canonical else None
        if not warnings:
            if len(canonical) == 0:
                mode = 'none'
            elif len(canonical) == 1:
                mode = 'single'
            elif keys:
                can_switch_mode = True
                mode = _mode_name_for(strategy, keys[0])
        revision = hashlib.sha256(
            json.dumps(
                {'strategy': strategy, 'slots': deduped['id_to_key'],
                 'order': [(r.get('id'), r.get('label'), r.get('priority', 0)) for r in ordered_all]},
                sort_keys=True,
            ).encode()
        ).hexdigest()
        accounts = []
        for item in canonical:
            row = item['row']
            reset = row.get('last_error_reset_at')
            if isinstance(reset, (int, float)):
                try:
                    reset = datetime.fromtimestamp(reset, tz=timezone.utc).isoformat()
                except (ValueError, OverflowError, OSError):
                    reset = None
            elif not isinstance(reset, str):
                reset = None
            accounts.append({
                'key': item['key'],
                'id': row.get('id'),
                'label': row.get('label', 'Unlabelled'),
                'status': row.get('last_status', 'unknown'),
                'cooldown_until': reset,
                'unexpected': False,
            })
        for bad in deduped['invalid_rows']:
            if isinstance(bad, dict):
                accounts.append({
                    'key': None,
                    'id': bad.get('id'),
                    'label': bad.get('label', 'Unlabelled'),
                    'status': bad.get('last_status', 'unknown'),
                    'cooldown_until': None,
                    'unexpected': True,
                })
        cli_slots = {}
        for k, home_dir in self.codex_cli_homes.items():
            try:
                auth_file = Path(home_dir) / 'auth.json'
                saved = auth_file.is_file() and auth_file.stat().st_size > 10
            except OSError:
                saved = False
            cli_slots[k] = {'saved': saved}
        profile_name = self._profile_name()
        runtime_hooks = rt.read_runtime_hooks_status(expected_version=rt.PLUGIN_VERSION)
        pool_config = rt.read_pool_config(self.home)
        codex_ratio = pool_config['ratios'].get('openai-codex', list(rt.DEFAULT_WEIGHTED_RATIO))
        return {
            'api_version': 4,
            'plugin_version': rt.PLUGIN_VERSION,
            'profile': profile_name,
            'mode': mode,
            'strategy': strategy,
            'primary': primary_key,
            'primary_id': primary_id,
            'can_switch_mode': can_switch_mode,
            'has_pending_recovery': has_pending,
            'pool_ratio': codex_ratio,
            'pool_config': pool_config,
            'runtime_hooks': runtime_hooks,
            'fetched_at': now_iso(),
            'revision': revision,
            'accounts': accounts,
            'ignored_duplicates': deduped['ignored_duplicates'],
            'cli_slots': cli_slots,
            'warnings': warnings,
            'effect': EFFECT,
        }

    def _binding_view(self, rt, rows):
        # Project saved IDs onto today's letters without rewriting any chat settings.
        store = rt.read_session_bindings(self.home)
        provider = 'openai-codex'
        keys = rt.dedupe_codex_rows(rows)['id_to_key']
        for sid, entry in store['bindings'].items():
            if not isinstance(entry, dict):
                continue
            pins, ids = entry.get('providers'), entry.get('provider_ids')
            if not isinstance(pins, dict) or not pins.get(provider):
                continue
            if isinstance(ids, dict) and isinstance(ids.get(provider), str):
                pins[provider] = keys.get(ids[provider], pins[provider])
            # Old observations cannot be re-attributed from a display label.
            runtime = store['runtime'].get(sid)
            observed = runtime.get(provider) if isinstance(runtime, dict) else None
            if isinstance(observed, dict) and observed.get('pinned') != pins[provider]:
                runtime.pop(provider, None)
        return store

    def accounts_catalog(self):
        self._check_scope()
        rt = _load_runtime_module()
        try:
            config, _, rows = self._read()
        except ControlError:
            config, rows = {}, []
        providers = rt.discover_all_providers(
            self.home,
            agy_accounts_obj=self.agy,
            default_claude_dir=self.default_claude_dir,
            config=config,
        )
        store = self._binding_view(rt, rows)
        pool_config = rt.read_pool_config(self.home)
        codex_ratio = pool_config['ratios'].get('openai-codex', list(rt.DEFAULT_WEIGHTED_RATIO))
        return {
            'api_version': 4,
            'plugin_version': rt.PLUGIN_VERSION,
            'profile': self._profile_name(),
            'fetched_at': now_iso(),
            'pool_ratio': codex_ratio,
            'pool_config': pool_config,
            'runtime_hooks': rt.read_runtime_hooks_status(expected_version=rt.PLUGIN_VERSION),
            'providers': providers,
            'bindings': store['bindings'],
            'runtime': store['runtime'],
        }

    def get_session_bindings(self, session_id=None, stored_session_id=None):
        self._check_scope()
        rt = _load_runtime_module()
        _, _, rows = self._read()
        store = self._binding_view(rt, rows)
        result = {
            'api_version': 4,
            'profile': self._profile_name(),
            'fetched_at': now_iso(),
            'bindings': store['bindings'],
            'runtime': store['runtime'],
        }
        ids = [s.strip() for s in (stored_session_id, session_id) if isinstance(s, str) and s.strip()]
        if ids:
            key = rt._find_binding_key(store['bindings'], ids) or next((i for i in ids if i in store['runtime']), None)
            entry = store['bindings'].get(key) or {} if key else {}
            result['session'] = {
                'session_key': key or ids[0],
                'providers': dict(entry.get('providers') or {}),
                'provider_ids': dict(entry.get('provider_ids') or {}),
                'runtime': dict(store['runtime'].get(key) or {}) if key else {},
            }
        return result

    def set_session_binding(self, *, session_id=None, stored_session_id=None, provider, account=None):
        self._check_scope()
        rt = _load_runtime_module()
        try:
            config, _, _ = self._read()
        except ControlError:
            config = {}
        providers = rt.discover_all_providers(
            self.home,
            agy_accounts_obj=self.agy,
            default_claude_dir=self.default_claude_dir,
            config=config,
        )
        pmap = {p['provider']: p for p in providers}
        if provider not in pmap:
            raise ControlError(422, f'Unknown or unlinked provider: {provider}')
        clean_acct = account.strip() if isinstance(account, str) else ''
        is_clear = not clean_acct or clean_acct.lower() == 'auto'
        caps = pmap[provider].get('capabilities') if isinstance(pmap[provider].get('capabilities'), dict) else {}
        if not is_clear and caps.get('pin') is False:
            raise ControlError(422, f'Per-chat pinning is not active for {provider} on this gateway.')
        matched_id = None
        if not is_clear:
            acct_list = pmap[provider]['accounts']
            matched = next((a for a in acct_list if a['key'] == clean_acct or (a.get('id') and a['id'] == clean_acct)), None)
            if matched is None:
                raise ControlError(422, f'Unknown account {clean_acct!r} for provider {provider}.')
            clean_acct = matched['key']
            matched_id = matched.get('id')
        try:
            saved = rt.set_session_binding(
                self.home,
                session_id=session_id,
                stored_session_id=stored_session_id,
                provider=provider,
                account=None if is_clear else clean_acct,
                account_id=None if is_clear else matched_id,
            )
        except ValueError as err:
            raise ControlError(422, str(err)) from None
        return {
            'api_version': 4,
            'profile': self._profile_name(),
            'fetched_at': now_iso(),
            **saved,
        }

    def set_pool_ratio(self, *, provider='openai-codex', primary_pct=None, secondary_pct=None, ratio=None):
        self._check_scope()
        rt = _load_runtime_module()
        alias_map = {
            'codex': 'openai-codex',
            'openai-codex': 'openai-codex',
            'antigravity': 'antigravity-subscription-directsdk',
            'antigravity-subscription-directsdk': 'antigravity-subscription-directsdk',
            'all': 'all',
        }
        prov_key = alias_map.get(str(provider or 'openai-codex').strip().lower())
        if not prov_key:
            raise ControlError(422, f'Unsupported pool provider: {provider!r}')
        raw_val = ratio
        if raw_val is None:
            if primary_pct is None:
                raise ControlError(422, 'Specify primary_pct (5-95) or ratio (e.g. [60, 40] or "60/40").')
            raw_val = (primary_pct, 100 - primary_pct) if secondary_pct is None else (primary_pct, secondary_pct)
        try:
            norm = rt.normalize_pool_ratio(raw_val)
        except ValueError as err:
            raise ControlError(422, str(err)) from None
        targets = ['openai-codex', 'antigravity-subscription-directsdk'] if prov_key == 'all' else [prov_key]
        for target in targets:
            rt.write_pool_ratio(self.home, target, norm)
        pool_config = rt.read_pool_config(self.home)
        return {
            'api_version': 4,
            'plugin_version': rt.PLUGIN_VERSION,
            'profile': self._profile_name(),
            'provider': prov_key,
            'pool_ratio': [norm[0], norm[1]],
            'pool_config': pool_config,
            'fetched_at': now_iso(),
        }

    def analytics_summary(self, *, account=None, window='30d', tz=None, source=None, provider=None, refresh=False, start_date=None, end_date=None):
        self._check_scope()
        ua = _load_analytics_module()
        rt = _load_runtime_module()
        try:
            if account is not None:
                ua.require_account(ua.account_options(self.home, self.accounts_catalog()), provider, account)
            summary = ua.build_usage_summary(
                self.home,
                account_filter=account,
                user_home=self.agy.live_home,
                window=window,
                start_date=start_date,
                end_date=end_date,
                tz=tz,
                source_filter=source,
                provider_filter=provider,
                refresh=bool(refresh),
            )
        except ValueError as err:
            raise ControlError(422, str(err)) from None
        return {
            'api_version': 4,
            'plugin_version': rt.PLUGIN_VERSION,
            'profile': self._profile_name(),
            **summary,
        }

    def _analytics_sources_meta(self, ua, cfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
        allow_other = cfg.get('include_other_profiles') is True
        locs = ua.discover_source_locations(
            self.home,
            user_home=self.agy.live_home,
            include_other_profiles=allow_other,
            selected_profiles=cfg.get('selected_profiles'),
        )
        out: dict[str, dict[str, Any]] = {}
        for sid, meta in ua.SOURCE_META.items():
            loc = locs[sid]
            entry: dict[str, Any] = {
                'id': sid,
                'label': meta['label'],
                'kind': meta['kind'],
                'installed': bool(loc['installed']),
                'enabled': bool(cfg['enabled_sources'].get(sid, True)),
                'paths_count': len(loc['paths']),
            }
            if sid == 'hermes':
                entry['profile_scope'] = ua.profile_scope(cfg)
            out[sid] = entry
        return out

    def analytics_config(self):
        self._check_scope()
        ua = _load_analytics_module()
        rt = _load_runtime_module()
        cfg = ua.read_analytics_config(self.home)
        return {
            'api_version': 4,
            'plugin_version': rt.PLUGIN_VERSION,
            'profile': self._profile_name(),
            'fetched_at': now_iso(),
            'config': ua.public_analytics_config(self.home, cfg),
            'active_profile': ua.active_profile_name(self.home),
            'capabilities': {'profile_selection': True},
            'sources': self._analytics_sources_meta(ua, cfg),
            'retention_presets': list(ua.VALID_RETENTION_PRESETS),
        }

    def update_analytics_config(self, patch_doc: dict[str, Any]):
        self._check_scope()
        ua = _load_analytics_module()
        rt = _load_runtime_module()
        try:
            cfg = ua.write_analytics_config(self.home, patch_doc)
        except ValueError as err:
            raise ControlError(422, str(err)) from None
        return {
            'api_version': 4,
            'plugin_version': rt.PLUGIN_VERSION,
            'profile': self._profile_name(),
            'fetched_at': now_iso(),
            'config': ua.public_analytics_config(self.home, cfg),
            'active_profile': ua.active_profile_name(self.home),
            'capabilities': {'profile_selection': True},
            'sources': self._analytics_sources_meta(ua, cfg),
        }

    def analytics_profiles(self):
        self._check_scope()
        return _load_analytics_module().list_eligible_profiles(self.home)

    def machine_inventory(self, *, window='30d', tz=None, refresh=False, start_date=None, end_date=None):
        self._check_scope()
        catalog = self.accounts_catalog()
        analytics = self.analytics_summary(window=window, tz=tz, refresh=refresh, start_date=start_date, end_date=end_date)
        return {
            'api_version': 4,
            'plugin_version': catalog['plugin_version'],
            'profile': catalog['profile'],
            'fetched_at': now_iso(),
            'pool_config': catalog['pool_config'],
            'runtime_hooks': catalog['runtime_hooks'],
            'providers': catalog['providers'],
            'analytics': {
                'window': analytics['window'],
                'start_date': analytics.get('start_date'),
                'end_date': analytics.get('end_date'),
                'days_in_range': analytics.get('days_in_range'),
                'time_zone': analytics['time_zone'],
                'totals': analytics['totals'],
                'by_source': analytics['by_source'],
                'top_models': analytics['by_model'][:10],
                'retention_days': analytics['retention_days'],
                'retention_clipped': analytics.get('retention_clipped', False),
            },
        }


class ModeRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: str | None = Field(default=None, min_length=1, max_length=32)
    strategy: Literal['fill_first', 'round_robin'] | None = None
    primary: str | None = Field(default=None, min_length=1, max_length=120)
    revision: str = Field(min_length=1, max_length=64)
    pool_ratio: list[int] | str | int | None = None

    @model_validator(mode='after')
    def _validate_mode_or_strategy(self):
        if self.strategy is not None:
            if not self.primary:
                raise ValueError('primary is required when strategy is set')
            return self
        if not self.mode:
            raise ValueError('mode or strategy+primary is required')
        return self


class AgySelectRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account: Literal['A', 'B']
    revision: str = Field(min_length=1, max_length=64)
    stop_workers: bool = False


class AgyModeRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: Literal['a_first', 'b_first', 'pool_ab', 'pool_ba']
    revision: str = Field(min_length=1, max_length=64)
    stop_workers: bool = False
    pool_ratio: list[int] | str | int | None = None


class PoolRatioRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    provider: str = Field(default='openai-codex', min_length=1, max_length=64)
    primary_pct: int | None = Field(default=None, ge=5, le=95)
    secondary_pct: int | None = Field(default=None, ge=5, le=95)
    ratio: list[int] | str | int | None = None


class AnalyticsConfigRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    enabled_sources: dict[str, bool] | None = None
    include_other_profiles: StrictBool | None = None
    selected_profiles: list[str] | None = None
    share_usage: StrictBool | None = None
    budget_usd: float | None = Field(default=None, ge=0, le=1e9, strict=True, allow_inf_nan=False)
    retention_days: int | str | None = None
    custom_pricing: dict[str, dict[str, float]] | None = None
    model_aliases: dict[str, str] | None = None
    model_filter: dict[str, Any] | None = None

    @model_validator(mode='after')
    def _reject_null_include_other_profiles(self):
        if 'include_other_profiles' in self.model_fields_set and self.include_other_profiles is None:
            raise ValueError('include_other_profiles must be a boolean')
        if 'budget_usd' in self.model_fields_set and self.budget_usd is None:
            raise ValueError('Provide a numeric budget')
        if 'share_usage' in self.model_fields_set and self.share_usage is None:
            raise ValueError('share_usage must be a boolean')
        if 'selected_profiles' in self.model_fields_set and self.selected_profiles is None:
            raise ValueError('selected_profiles must be a list')
        return self


class SessionBindingRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    session_id: str | None = Field(default=None, max_length=160)
    stored_session_id: str | None = Field(default=None, max_length=160)
    provider: str = Field(min_length=1, max_length=120)
    account: str | None = Field(default=None, max_length=120)


def _resolve_trusted_public_origin(normalize_fn):
    try:
        from hermes_cli.dashboard_auth.prefix import resolve_public_url
        public_url = resolve_public_url()
        if public_url:
            return normalize_fn(public_url, allow_path=True)
    except Exception:
        pass
    return None


def create_router(controller):
    routes = APIRouter()

    def check_request(request, *, write=False):
        qp_profile = (request.query_params.get('profile') or '').strip()
        hdr_profile = (request.headers.get('x-hermes-profile') or '').strip()
        if qp_profile and hdr_profile and qp_profile != hdr_profile:
            raise HTTPException(403, 'Conflicting profile parameters.')
        requested_profile = qp_profile or hdr_profile
        active_profile = controller._profile_name()
        if controller.require_default:
            if (requested_profile or 'default') != 'default' or active_profile != 'default':
                raise HTTPException(403, 'This panel controls the default profile only.')
        elif requested_profile and requested_profile != active_profile:
            raise HTTPException(403, f'Requested profile {requested_profile!r} does not match active profile {active_profile!r}.')
        if write:
            origin = request.headers.get('origin')

            def normalized(value, *, allow_path=False):
                parsed = urlsplit(str(value))
                if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
                    return None
                if not allow_path and (parsed.path not in ('', '/') or parsed.query or parsed.fragment):
                    return None
                return (parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80))

            base_norm = normalized(str(request.base_url), allow_path=True)
            allowed_origins = {o for o in (base_norm, _resolve_trusted_public_origin(normalized)) if o is not None}
            try:
                if origin:
                    norm_origin = normalized(origin)
                    if norm_origin is None or norm_origin not in allowed_origins:
                        raise HTTPException(403, 'Cross-origin account changes are not allowed.')
            except ValueError:
                raise HTTPException(403, 'Invalid browser origin.') from None
            sec_fetch_site = (request.headers.get('sec-fetch-site') or '').strip().lower()
            if sec_fetch_site and sec_fetch_site not in ('same-origin', 'none'):
                raise HTTPException(403, 'Cross-site account changes are not allowed.')
            referer = request.headers.get('referer')
            if not origin and referer:
                try:
                    if normalized(referer, allow_path=True) not in allowed_origins:
                        raise HTTPException(403, 'Cross-origin account changes are not allowed.')
                except ValueError:
                    raise HTTPException(403, 'Invalid browser referer.') from None
            explicit_auth = request.headers.get('authorization', '').startswith('Bearer ') or bool(request.headers.get('x-hermes-session-token'))
            content_type = (request.headers.get('content-type') or '').split(';', 1)[0].strip().lower()
            verified_dashboard_session = getattr(request.state, 'session', None) is not None and content_type == 'application/json'
            if not origin and request.headers.get('cookie') and not explicit_auth and not verified_dashboard_session:
                raise HTTPException(403, 'Cookie-authenticated changes require a valid same-origin header.')

    def invoke(function, *args, **kwargs):
        try:
            return function(*args, **kwargs)
        except ControlError as error:
            raise HTTPException(error.status, error.message) from None
        except Exception as exc:
            err_id = _log_sanitized_error(getattr(function, '__name__', 'operation'), exc)
            raise HTTPException(503, f'Local account operation failed (ref {err_id}); no credential details are exposed.') from None

    @routes.get('/status')
    def status(request: Request):
        check_request(request)
        return invoke(controller.status)

    @routes.get('/accounts')
    def accounts(request: Request):
        check_request(request)
        return invoke(controller.accounts_catalog)

    @routes.get('/session-binding')
    def get_session_binding(request: Request, session_id: str | None = None, stored_session_id: str | None = None):
        check_request(request)
        return invoke(controller.get_session_bindings, session_id, stored_session_id)

    @routes.post('/session-binding')
    def post_session_binding(request: Request, body: SessionBindingRequest):
        check_request(request, write=True)
        return invoke(
            controller.set_session_binding,
            session_id=body.session_id,
            stored_session_id=body.stored_session_id,
            provider=body.provider,
            account=body.account,
        )

    @routes.get('/usage')
    def usage(request: Request, account: str | None = None, refresh: bool = False):
        check_request(request)
        return invoke(controller.usage, account, refresh)

    @routes.get('/antigravity/accounts')
    def antigravity_accounts(request: Request):
        check_request(request)
        return invoke(controller.antigravity_status)

    @routes.post('/antigravity/select')
    def antigravity_select(request: Request, body: AgySelectRequest):
        check_request(request, write=True)
        return invoke(controller.antigravity_select, body.account, body.revision, body.stop_workers)

    @routes.post('/antigravity/mode')
    def antigravity_mode(request: Request, body: AgyModeRequest):
        check_request(request, write=True)
        return invoke(controller.antigravity_mode, body.mode, body.revision, body.stop_workers, pool_ratio=body.pool_ratio)

    @routes.post('/mode')
    def mode(request: Request, body: ModeRequest):
        check_request(request, write=True)
        return invoke(
            controller.apply_mode,
            body.mode,
            body.revision,
            strategy=body.strategy,
            primary=body.primary,
            pool_ratio=body.pool_ratio,
        )

    @routes.post('/pool/ratio')
    def set_pool_ratio(request: Request, body: PoolRatioRequest):
        check_request(request, write=True)
        return invoke(
            controller.set_pool_ratio,
            provider=body.provider,
            primary_pct=body.primary_pct,
            secondary_pct=body.secondary_pct,
            ratio=body.ratio,
        )

    @routes.get('/analytics/accounts')
    def analytics_accounts(request: Request):
        check_request(request)
        return _load_analytics_module().account_options(controller.home, invoke(controller.accounts_catalog))

    @routes.get('/analytics/export')
    def export(request: Request, format: str, window: str = '30d', start_date: str | None = None,
               end_date: str | None = None, tz: str | None = None, source: str | None = None,
               provider: str | None = None, account: str | None = None, refresh: bool = False):
        summary = analytics_summary(request, window, start_date, end_date, tz, source, provider, account, refresh)
        try:
            return _load_analytics_module().export_report(summary, format)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @routes.post('/analytics/export')
    def save_export(request: Request, format: str, window: str = '30d', start_date: str | None = None,
                    end_date: str | None = None, tz: str | None = None, source: str | None = None,
                    provider: str | None = None, account: str | None = None):
        check_request(request, write=True)
        report = export(request, format, window, start_date, end_date, tz, source, provider, account)
        return invoke(_load_analytics_module().stage_report, controller.home, report)

    @routes.get('/analytics/summary')
    def analytics_summary(
        request: Request,
        window: str = '30d',
        start_date: str | None = None,
        end_date: str | None = None,
        tz: str | None = None,
        source: str | None = None,
        provider: str | None = None,
        account: str | None = None,
        refresh: bool = False,
    ):
        check_request(request)
        return invoke(
            controller.analytics_summary,
            account=account,
            window=window,
            start_date=start_date,
            end_date=end_date,
            tz=tz,
            source=source,
            provider=provider,
            refresh=refresh,
        )

    @routes.get('/analytics/config')
    def get_analytics_config(request: Request):
        check_request(request)
        return invoke(controller.analytics_config)

    @routes.get('/analytics/profiles')
    def get_analytics_profiles(request: Request):
        check_request(request)
        return invoke(controller.analytics_profiles)

    @routes.post('/analytics/config')
    def post_analytics_config(request: Request, body: AnalyticsConfigRequest):
        check_request(request, write=True)
        patch_doc = {k: v for k, v in body.model_dump().items() if v is not None}
        return invoke(controller.update_analytics_config, patch_doc)

    @routes.get('/inventory')
    def inventory(
        request: Request,
        window: str = '30d',
        start_date: str | None = None,
        end_date: str | None = None,
        tz: str | None = None,
        refresh: bool = False,
    ):
        check_request(request)
        return invoke(
            controller.machine_inventory,
            window=window,
            start_date=start_date,
            end_date=end_date,
            tz=tz,
            refresh=refresh,
        )

    @routes.post('/recover')
    def recover(request: Request):
        check_request(request, write=True)
        return invoke(controller.recover_pending)

    return routes


controller = AccountController(None, require_default=False)
router = create_router(controller)
