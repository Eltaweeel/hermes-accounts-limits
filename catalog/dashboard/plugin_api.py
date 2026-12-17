"""Accounts & Limits (Catalog Edition) dashboard API.

Mounted at /api/plugins/accounts-limits/. Uses only public Hermes plugin APIs:
- agent.credential_pool.read_credential_pool / get_pool_strategy (metadata only; secrets stripped)
- agent.account_usage.fetch_account_usage (read-only public usage windows)
- hermes_cli.config.load_config_readonly / set_config_value (pool strategies)
- hermes_constants.get_hermes_home (profile-aware data directory)
- local sibling usage_analytics.py (read-only numeric token/cost rollups)

Never reads .env, auth.json, or vendor token files directly. Never patches Hermes core.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import math
import os
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, StrictBool, model_validator

PLUGIN_VERSION = '5.2.0'
EDITION = 'catalog'
DEFAULT_WEIGHTED_RATIO = (70, 30)
POOL_RATIO_PRESETS = ((50, 50), (60, 40), (70, 30), (80, 20), (90, 10))
POOL_RATIO_MIN_PCT = 5
POOL_RATIO_MAX_PCT = 95
SUPPORTED_STRATEGIES = ('fill_first', 'round_robin', 'least_used', 'random')

# URLs, raw provider errors and nested metadata may contain credentials.
_SAFE_ROW_FIELDS = ('id', 'label', 'auth_type', 'last_status')

_ANALYTICS_MOD: Any = None
_USAGE_CACHE_LOCK = threading.Lock()
_USAGE_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_USAGE_TTL_SECONDS = 30.0

router = APIRouter()


def _hermes_home() -> Path:
    try:
        from hermes_constants import get_hermes_home
        return Path(get_hermes_home())
    except Exception:
        env_home = os.environ.get('HERMES_HOME', '').strip()
        return Path(env_home) if env_home else (Path.home() / '.hermes')


def _load_analytics() -> Any:
    global _ANALYTICS_MOD
    if _ANALYTICS_MOD is not None:
        return _ANALYTICS_MOD
    path = Path(__file__).resolve().with_name('usage_analytics.py')
    spec = importlib.util.spec_from_file_location('accounts_limits_catalog_usage_analytics', path)
    if spec is None or spec.loader is None:
        raise RuntimeError('usage_analytics.py not found')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _ANALYTICS_MOD = mod
    return mod


def normalize_pool_ratio(value: Any) -> dict[str, Any]:
    """Validate and normalize a primary/secondary split (5..95 summing to 100)."""
    primary: int | None = None
    secondary: int | None = None
    if isinstance(value, dict):
        raw_p = value.get('primary_pct', value.get('primary'))
        raw_s = value.get('secondary_pct', value.get('secondary'))
        if raw_p is not None:
            primary = int(raw_p)
        if raw_s is not None:
            secondary = int(raw_s)
    elif isinstance(value, (list, tuple)) and len(value) == 2:
        primary, secondary = int(value[0]), int(value[1])
    elif isinstance(value, str) and value.strip():
        text = value.strip().replace(':', '/').replace('-', '/').replace(',', '/')
        parts = [p.strip().rstrip('%') for p in text.split('/') if p.strip()]
        if len(parts) == 1:
            primary = int(parts[0])
        elif len(parts) == 2:
            primary, secondary = int(parts[0]), int(parts[1])
        else:
            raise ValueError('Pool ratio must be a percentage or primary/secondary pair (e.g. 60/40)')
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        primary = int(round(value))
    else:
        raise ValueError('Pool ratio must be provided as primary_pct or primary/secondary pair')

    if primary is None and secondary is not None:
        primary = 100 - secondary
    if primary is None:
        raise ValueError('Missing primary_pct in pool ratio')
    if secondary is None:
        secondary = 100 - primary
    if primary + secondary != 100:
        raise ValueError(f'Primary ({primary}%) and secondary ({secondary}%) must sum to 100%')
    if not (POOL_RATIO_MIN_PCT <= primary <= POOL_RATIO_MAX_PCT):
        raise ValueError(f'Primary percentage must be between {POOL_RATIO_MIN_PCT}% and {POOL_RATIO_MAX_PCT}%')
    return {
        'primary_pct': primary,
        'secondary_pct': secondary,
        'label': f'{primary}/{secondary}',
        'schedule_preview': list(build_weighted_schedule(primary, secondary)),
    }


def build_weighted_schedule(primary_pct: int, secondary_pct: int | None = None) -> tuple[int, ...]:
    """Smoothly interleaved deterministic slot schedule (0=primary, 1=secondary)."""
    if secondary_pct is None:
        secondary_pct = 100 - primary_pct
    divisor = math.gcd(primary_pct, secondary_pct) or 1
    p_count = max(1, primary_pct // divisor)
    s_count = max(1, secondary_pct // divisor)
    total = p_count + s_count
    schedule: list[int] = []
    acc_p = 0
    acc_s = 0
    for _ in range(total):
        acc_p += p_count
        acc_s += s_count
        if acc_p >= acc_s:
            schedule.append(0)
            acc_p -= total
        else:
            schedule.append(1)
            acc_s -= total
    return tuple(schedule)


def _pool_config_path(home: Path) -> Path:
    return home / 'account-controls' / 'pool-config.json'


def read_pool_config(home: Path) -> dict[str, dict[str, Any]]:
    path = _pool_config_path(home)
    raw: dict[str, Any] = {}
    if path.is_file():
        try:
            parsed = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(parsed, dict):
                raw = parsed.get('providers') if isinstance(parsed.get('providers'), dict) else parsed
        except (OSError, ValueError):
            raw = {}
    out: dict[str, dict[str, Any]] = {}
    for provider, cfg in raw.items():
        if not isinstance(provider, str) or not provider.strip():
            continue
        try:
            out[provider] = normalize_pool_ratio(cfg)
        except (TypeError, ValueError):
            continue
    return out


def write_pool_ratio(home: Path, provider: str, ratio: Any) -> dict[str, Any]:
    clean_provider = str(provider or '').strip()
    if not clean_provider or len(clean_provider) > 64:
        raise ValueError('Invalid provider name')
    norm = normalize_pool_ratio(ratio)
    current = read_pool_config(home)
    current[clean_provider] = norm
    path = _pool_config_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        'version': PLUGIN_VERSION,
        'updated_at': datetime.now(timezone.utc).isoformat(),
        'providers': {
            k: {'primary_pct': v['primary_pct'], 'secondary_pct': v['secondary_pct']}
            for k, v in current.items()
        },
    }
    fd, tmp_name = tempfile.mkstemp(prefix='pool-config.', suffix='.tmp', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(payload, fh, indent=2, sort_keys=True)
            fh.write('\n')
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return norm


def _sanitize_row(row: Any, index: int) -> dict[str, Any]:
    if not isinstance(row, dict):
        return {'id': f'slot-{index}', 'label': 'Unlabelled account', 'priority': index}
    clean: dict[str, Any] = {}
    for field in _SAFE_ROW_FIELDS:
        val = row.get(field)
        if isinstance(val, str):
            clean[field] = val
    for field, fallback in (('priority', 9999), ('request_count', 0)):
        try:
            clean[field] = int(row.get(field, fallback))
        except (ValueError, TypeError, OverflowError):
            clean[field] = fallback
    if not clean.get('id'):
        clean['id'] = f'slot-{index}'
    if not clean.get('label'):
        clean['label'] = f"Account {clean['id']}" if row.get('id') else 'Unlabelled account'
    return clean


def _read_public_pools() -> dict[str, list[dict[str, Any]]]:
    """Read linked provider pool metadata via Hermes's public credential_pool API."""
    try:
        from agent.credential_pool import read_credential_pool
        raw = read_credential_pool()
    except Exception:
        return {}
    if not isinstance(raw, dict):
        return {}
    pools: dict[str, list[dict[str, Any]]] = {}
    for provider, entries in raw.items():
        if not isinstance(provider, str) or not isinstance(entries, list) or not entries:
            continue
        sanitized = [_sanitize_row(row, idx) for idx, row in enumerate(entries)]
        sanitized.sort(key=lambda r: r['priority'])
        pools[provider] = sanitized
    return pools


def _read_provider_strategy(provider: str) -> str:
    try:
        from agent.credential_pool import get_pool_strategy
        strategy = str(get_pool_strategy(provider) or '').strip()
        if strategy:
            return strategy
    except Exception:
        pass
    try:
        from hermes_cli.config import load_config_readonly
        cfg = load_config_readonly() or {}
        strategies = cfg.get('credential_pool_strategies') or {}
        if isinstance(strategies, dict) and strategies.get(provider):
            return str(strategies[provider])
    except Exception:
        pass
    return 'fill_first'


def _discover_plugin_providers() -> dict[str, dict[str, Any]]:
    """Discover user-installed Hermes model-provider plugins via public providers API."""
    try:
        from providers import list_providers, provider_source
        from providers.base import ProviderProfile
    except Exception:
        return {}
    found: dict[str, dict[str, Any]] = {}
    try:
        profiles = list_providers()
    except Exception:
        return {}
    for prof in profiles:
        name = str(getattr(prof, 'name', '') or '').strip()
        if not name:
            continue
        try:
            src = provider_source(name)
        except Exception:
            src = None
        if src != 'user':
            continue
        has_hook = type(prof).fetch_account_usage is not ProviderProfile.fetch_account_usage
        if not has_hook:
            continue
        found[name] = {
            'provider': name,
            'display_name': str(getattr(prof, 'display_name', '') or '').strip() or name,
            'plugin_source': src,
            'auth_type': getattr(prof, 'auth_type', None),
            'has_usage_hook': True,
        }
    return found


def _build_status(home: Path) -> dict[str, Any]:
    pools = _read_public_pools()
    plugin_provs = _discover_plugin_providers()
    ratios = read_pool_config(home)
    all_providers = sorted(set(pools.keys()) | set(plugin_provs.keys()))
    providers_out: list[dict[str, Any]] = []
    for provider in all_providers:
        accounts = pools.get(provider) or []
        pmeta = plugin_provs.get(provider) or {}
        has_pool = bool(accounts)
        ratio = ratios.get(provider) or normalize_pool_ratio(DEFAULT_WEIGHTED_RATIO)
        providers_out.append({
            'provider': provider,
            'display_name': pmeta.get('display_name') or provider,
            'source': 'credential_pool' if has_pool else 'provider_plugin',
            'has_pool': has_pool,
            'has_usage_hook': bool(pmeta.get('has_usage_hook') or provider in ('openai-codex', 'anthropic', 'openrouter')),
            'strategy': _read_provider_strategy(provider) if has_pool else None,
            'pool_ratio': ratio if has_pool else None,
            'account_count': len(accounts),
            'accounts': accounts,
        })
    return {
        'plugin_version': PLUGIN_VERSION,
        'edition': EDITION,
        'fetched_at': datetime.now(timezone.utc).isoformat(),
        'supported_strategies': list(SUPPORTED_STRATEGIES),
        'ratio_presets': [
            {'primary_pct': p, 'secondary_pct': s, 'label': f'{p}/{s}'}
            for p, s in POOL_RATIO_PRESETS
        ],
        'providers': providers_out,
        'ratios': ratios,
    }


def _snapshot_to_dict(provider: str, snap: Any) -> dict[str, Any]:
    windows_out: list[dict[str, Any]] = []
    for win in getattr(snap, 'windows', None) or ():
        used = getattr(win, 'used_percent', None)
        remaining = getattr(win, 'remaining_percent', None)
        if used is None and remaining is not None:
            used = max(0.0, min(100.0, 100.0 - float(remaining)))
        if remaining is None and used is not None:
            remaining = max(0.0, min(100.0, 100.0 - float(used)))
        resets_at = getattr(win, 'reset_at', None) or getattr(win, 'resets_at', None)
        if hasattr(resets_at, 'isoformat'):
            resets_at = resets_at.isoformat()
        windows_out.append({
            'label': str(getattr(win, 'label', None) or getattr(win, 'name', None) or 'Window'),
            'used_percent': round(float(used), 1) if used is not None else None,
            'remaining_percent': round(float(remaining), 1) if remaining is not None else None,
            'resets_at': resets_at,
            'estimated_limit_at': _load_analytics().limit_forecast(getattr(win, 'label', ''), used, resets_at),
        })
    unavail = getattr(snap, 'unavailable_reason', None)
    unavail_str = str(unavail).strip()[:240] if isinstance(unavail, str) and unavail.strip() else None
    avail_attr = getattr(snap, 'available', None)
    ok = bool(avail_attr) if avail_attr is not None else (bool(windows_out) and not unavail_str)
    details = [str(d) for d in (getattr(snap, 'details', None) or ()) if d]
    return {
        'provider': provider,
        'plan': getattr(snap, 'plan', None),
        'account_label': getattr(snap, 'account_label', None) or getattr(snap, 'label', None),
        'ok': ok,
        'error': None if ok else (unavail_str or 'No live usage window reported by Hermes'),
        'details': details,
        'windows': windows_out,
    }


def _fetch_usage_sync(home: Path, refresh: bool = False) -> dict[str, Any]:
    cache_key = str(home)
    now = time.monotonic()
    if not refresh:
        with _USAGE_CACHE_LOCK:
            cached = _USAGE_CACHE.get(cache_key)
            if cached and (now - cached[0]) < _USAGE_TTL_SECONDS:
                return cached[1]

    pools = _read_public_pools()
    plugin_provs = _discover_plugin_providers()
    all_providers = sorted(set(pools.keys()) | set(plugin_provs.keys()))
    results: list[dict[str, Any]] = []
    try:
        from agent.account_usage import describe_fetch_error, fetch_account_usage
    except Exception:
        fetch_account_usage = None
        describe_fetch_error = None

    for provider in all_providers:
        if fetch_account_usage is None:
            results.append({'provider': provider, 'ok': False, 'error': 'account_usage API unavailable', 'windows': []})
            continue
        err_holder: list[str] = []

        def _on_err(exc: BaseException, _holder: list[str] = err_holder) -> None:
            if describe_fetch_error is not None:
                try:
                    _holder.append(str(describe_fetch_error(exc)))
                    return
                except Exception:
                    pass
            _holder.append(type(exc).__name__)

        try:
            snap = fetch_account_usage(provider, read_only=True, on_error=_on_err)
            if snap is not None:
                results.append(_snapshot_to_dict(provider, snap))
            else:
                results.append({
                    'provider': provider,
                    'ok': False,
                    'error': err_holder[0] if err_holder else 'No live usage window reported by Hermes',
                    'windows': [],
                })
        except Exception as exc:
            results.append({
                'provider': provider,
                'ok': False,
                'error': describe_fetch_error(exc) if describe_fetch_error else type(exc).__name__,
                'windows': [],
            })

    payload = {
        'plugin_version': PLUGIN_VERSION,
        'fetched_at': datetime.now(timezone.utc).isoformat(),
        'providers': results,
    }
    with _USAGE_CACHE_LOCK:
        _USAGE_CACHE[cache_key] = (now, payload)
    return payload


class PoolRatioBody(BaseModel):
    provider: str = Field(..., min_length=1, max_length=64)
    primary_pct: int = Field(..., ge=POOL_RATIO_MIN_PCT, le=POOL_RATIO_MAX_PCT)
    secondary_pct: int | None = Field(default=None, ge=POOL_RATIO_MIN_PCT, le=POOL_RATIO_MAX_PCT)


class StrategyBody(BaseModel):
    provider: str = Field(..., min_length=1, max_length=64)
    strategy: str = Field(..., min_length=1, max_length=32)


class AnalyticsConfigBody(BaseModel):
    retention_days: int | str | None = None
    enabled_sources: dict[str, bool] | None = None
    include_other_profiles: StrictBool | None = None
    selected_profiles: list[str] | None = None
    share_usage: StrictBool | None = None
    budget_usd: float | None = Field(default=None, ge=0, le=1e9, strict=True, allow_inf_nan=False)
    custom_pricing: dict[str, dict[str, float]] | None = None
    model_aliases: dict[str, str] | None = None
    model_filter: dict[str, Any] | None = None
    model_filter_mode: str | None = None
    model_filter_list: list[str] | None = None

    @model_validator(mode='after')
    def _reject_null_include_other_profiles(self) -> AnalyticsConfigBody:
        if 'include_other_profiles' in self.model_fields_set and self.include_other_profiles is None:
            raise ValueError('include_other_profiles must be a boolean')
        if 'budget_usd' in self.model_fields_set and self.budget_usd is None:
            raise ValueError('Provide a numeric budget')
        if 'share_usage' in self.model_fields_set and self.share_usage is None:
            raise ValueError('share_usage must be a boolean')
        if 'selected_profiles' in self.model_fields_set and self.selected_profiles is None:
            raise ValueError('selected_profiles must be a list')
        return self


PoolRatioBody.model_rebuild()
StrategyBody.model_rebuild()
AnalyticsConfigBody.model_rebuild()


@router.get('/status')
async def get_status() -> dict[str, Any]:
    home = _hermes_home()
    return await asyncio.to_thread(_build_status, home)


@router.get('/usage')
async def get_usage(refresh: bool = Query(False)) -> dict[str, Any]:
    home = _hermes_home()
    return await asyncio.to_thread(_fetch_usage_sync, home, refresh)


@router.post('/pool/ratio')
async def set_pool_ratio(body: PoolRatioBody) -> dict[str, Any]:
    home = _hermes_home()
    ratio_input = {
        'primary_pct': body.primary_pct,
        'secondary_pct': body.secondary_pct if body.secondary_pct is not None else (100 - body.primary_pct),
    }
    try:
        norm = await asyncio.to_thread(write_pool_ratio, home, body.provider, ratio_input)
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from None
    return {'ok': True, 'provider': body.provider, 'pool_ratio': norm}


@router.post('/strategy')
async def set_strategy(body: StrategyBody) -> dict[str, Any]:
    strategy = body.strategy.strip()
    if strategy not in SUPPORTED_STRATEGIES:
        raise HTTPException(status_code=422, detail=f'Unsupported strategy: {strategy}')
    provider = body.provider.strip()
    if not provider or any(c in provider for c in '.\n\r '):
        raise HTTPException(status_code=422, detail='Invalid provider name')
    try:
        from hermes_cli.config import set_config_value
        await asyncio.to_thread(set_config_value, f'credential_pool_strategies.{provider}', strategy)
    except Exception as err:
        raise HTTPException(status_code=500, detail=f'Could not update strategy: {type(err).__name__}') from None
    return {'ok': True, 'provider': provider, 'strategy': strategy}


@router.get('/analytics/accounts')
async def analytics_accounts():
    home = _hermes_home()
    return _load_analytics().account_options(home, await asyncio.to_thread(_build_status, home))


@router.get('/analytics/export')
async def export(format: str, window: str = '30d', start_date: str | None = None,
                 end_date: str | None = None, tz: str = 'UTC', source: str | None = None,
                 provider: str | None = None, account: str | None = None, refresh: bool = False):
    summary = await get_analytics_summary(window, start_date, end_date, tz, source, provider, account, refresh)
    try:
        return await asyncio.to_thread(_load_analytics().export_report, summary, format)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post('/analytics/export')
async def save_export(format: str, window: str = '30d', start_date: str | None = None,
                      end_date: str | None = None, tz: str = 'UTC', source: str | None = None,
                      provider: str | None = None, account: str | None = None):
    home = _hermes_home()
    report = await export(format, window, start_date, end_date, tz, source, provider, account)
    return await asyncio.to_thread(_load_analytics().stage_report, home, report)


@router.get('/analytics/summary')
async def get_analytics_summary(
    window: str = Query('30d', pattern='^(24h|7d|30d|90d|ytd|custom)$'),
    start_date: str | None = Query(None, pattern=r'^\d{4}-\d{2}-\d{2}$'),
    end_date: str | None = Query(None, pattern=r'^\d{4}-\d{2}-\d{2}$'),
    tz: str = Query('UTC', max_length=64),
    source: str | None = Query(None, max_length=64),
    provider: str | None = Query(None, max_length=80),
    account: str | None = None,
    refresh: bool = Query(False),
) -> dict[str, Any]:
    home = _hermes_home()
    ua = _load_analytics()
    try:
        if account is not None:
            ua.require_account(await analytics_accounts(), provider, account)
        return await asyncio.to_thread(
            ua.build_usage_summary,
            home,
            account_filter=account,
            window=window,
            start_date=start_date,
            end_date=end_date,
            tz=tz,
            source_filter=source or None,
            provider_filter=provider or None,
            refresh=refresh,
        )
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from None


def _build_source_metadata(ua: Any, home: Path, cfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    allow_other = cfg.get('include_other_profiles') is True
    locs = ua.discover_source_locations(home, include_other_profiles=allow_other, selected_profiles=cfg.get('selected_profiles'))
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


@router.get('/analytics/config')
async def get_analytics_config() -> dict[str, Any]:
    home = _hermes_home()
    ua = _load_analytics()
    cfg = await asyncio.to_thread(ua.read_analytics_config, home)
    sources = await asyncio.to_thread(_build_source_metadata, ua, home, cfg)
    return {
        'config': ua.public_analytics_config(home, cfg),
        'active_profile': ua.active_profile_name(home),
        'capabilities': {'profile_selection': True},
        'sources': sources,
        'default_pricing': ua.DEFAULT_MODEL_PRICING,
        'all_sources': list(ua.ALL_SOURCE_KEYS),
    }


@router.get('/analytics/profiles')
async def get_analytics_profiles() -> dict[str, Any]:
    return await asyncio.to_thread(_load_analytics().list_eligible_profiles, _hermes_home())

@router.post('/analytics/config')
async def post_analytics_config(body: AnalyticsConfigBody) -> dict[str, Any]:
    home = _hermes_home()
    ua = _load_analytics()
    patch_data = body.model_dump(exclude_none=True)
    if 'model_filter' not in patch_data and ('model_filter_mode' in patch_data or 'model_filter_list' in patch_data):
        patch_data['model_filter'] = {
            'mode': patch_data.pop('model_filter_mode', 'all'),
            'models': patch_data.pop('model_filter_list', []),
        }
    try:
        updated = await asyncio.to_thread(ua.write_analytics_config, home, patch_data)
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from None
    sources = await asyncio.to_thread(_build_source_metadata, ua, home, updated)
    return {'ok': True, 'config': ua.public_analytics_config(home, updated), 'sources': sources,
            'active_profile': ua.active_profile_name(home),
            'capabilities': {'profile_selection': True}}


@router.get('/inventory')
async def get_inventory(
    window: str = Query('30d', pattern='^(24h|7d|30d|90d|ytd|custom)$'),
    start_date: str | None = Query(None, pattern=r'^\d{4}-\d{2}-\d{2}$'),
    end_date: str | None = Query(None, pattern=r'^\d{4}-\d{2}-\d{2}$'),
    tz: str = Query('UTC', max_length=64),
) -> dict[str, Any]:
    home = _hermes_home()
    ua = _load_analytics()
    status_data = await asyncio.to_thread(_build_status, home)
    try:
        analytics_data = await asyncio.to_thread(
            ua.build_usage_summary,
            home,
            window=window,
            start_date=start_date,
            end_date=end_date,
            tz=tz,
        )
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from None
    return {
        'plugin_version': PLUGIN_VERSION,
        'edition': EDITION,
        'status': status_data,
        'analytics': analytics_data,
    }
