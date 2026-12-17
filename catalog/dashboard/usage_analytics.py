"""T3 Code-inspired 90-day cost, token, cache & multi-source usage analytics for Accounts & Limits.

Design goals:
- Auto-discovers local AI subscription/agent usage across the machine (Hermes Agent profiles,
  OpenAI Codex CLI, Claude Code, OpenCode, Pi, Grok, Antigravity) with zero hardcoded usernames
  or personal paths. Honors standard env overrides (HERMES_HOME, CODEX_HOME, CLAUDE_CONFIG_DIR,
  OPENCODE_DATA_DIR, XDG_DATA_HOME, PI_CODING_AGENT_DIR, GROK_HOME, ANTIGRAVITY_DATA_DIR).
- 92-day local retention cache (configurable: 92 / 180 / 365 / 'unlimited') stored in
  $HERMES_HOME/account-controls/usage-history-cache.json so Claude Code's 30-day pruning or
  rotated CLI transcripts never erase 90-day analytics.
- Incremental mtime+size file index so warm reads return in milliseconds.
- Accurate token accounting with no double-counting:
  * Codex JSONL: monotonic deltas on total_token_usage (input_tokens includes cached_input_tokens).
  * Claude Code JSONL: deduplicated by message.id / requestId (keeps final streaming chunk).
  * Hermes state.db: reads session_model_usage + legacy sessions fallback (numeric columns only).
- API-equivalent USD cost estimation with per-model custom pricing, alias mapping ('Map to'),
  and include/exclude model filtering.
- DST-safe IANA timezone bucketing (24h hourly, 7d / 30d / 90d daily).
- Never reads or returns secrets, prompts, or message content.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import contextlib
import tempfile


class _CatalogRuntimeShim:
    """Minimal self-contained IO helpers for catalog edition (zero core overrides)."""

    @staticmethod
    def default_hermes_home() -> Path:
        try:
            from hermes_constants import get_hermes_home
            return Path(get_hermes_home())
        except Exception:
            env_home = os.environ.get('HERMES_HOME', '').strip()
            return Path(env_home) if env_home else (Path.home() / '.hermes')

    @classmethod
    def controls_dir(cls, home: Path | str | None = None) -> Path:
        base = Path(home) if home is not None else cls.default_hermes_home()
        return base / 'account-controls'

    @staticmethod
    def now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _read_json_unlocked(path: Path, default: Any) -> Any:
        if not path.is_file():
            return default
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return default

    @staticmethod
    def _write_json_atomic(path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f'.{path.name}.', suffix='.tmp', dir=str(path.parent))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as fh:
                json.dump(payload, fh, indent=2, sort_keys=True)
                fh.write('\n')
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    @staticmethod
    @contextlib.contextmanager
    def portable_file_lock(path: Path, timeout: float = 5.0):
        path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = path.with_name(f'{path.name}.lock')
        fh = open(lock_path, 'a+', encoding='utf-8')
        deadline = time.monotonic() + max(0.1, float(timeout))
        locked = False
        try:
            while True:
                try:
                    if os.name == 'nt':
                        import msvcrt
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        break
                    time.sleep(0.05)
            yield
        finally:
            if locked:
                try:
                    if os.name == 'nt':
                        import msvcrt
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            fh.close()


_rt = _CatalogRuntimeShim()

ANALYTICS_CONTRACT_VERSION: int = 1
DEFAULT_RETENTION_DAYS: int = 92
VALID_WINDOWS: tuple[str, ...] = ('24h', '7d', '30d', '90d', 'ytd', 'custom')
MAX_CUSTOM_RANGE_DAYS: int = 3660
VALID_RETENTION_PRESETS: tuple[int | str, ...] = (92, 180, 365, 'unlimited')

# All supported machine-local usage sources (order controls display order).
SOURCE_META: dict[str, dict[str, str]] = {
    'hermes': {'label': 'Hermes Agent', 'kind': 'runtime'},
    'codex': {'label': 'Codex CLI', 'kind': 'cli'},
    'claude': {'label': 'Claude Code', 'kind': 'cli'},
    'opencode': {'label': 'OpenCode', 'kind': 'cli'},
    'pi': {'label': 'Pi Agent', 'kind': 'cli'},
    'grok': {'label': 'Grok Build', 'kind': 'cli'},
    'antigravity': {'label': 'Antigravity', 'kind': 'cli'},
}
ALL_SOURCE_KEYS: tuple[str, ...] = tuple(SOURCE_META.keys())

# Default API-equivalent USD per 1M tokens: (input, cached_input, cache_write, output).
# Used to show API-equivalent value even on flat-rate subscriptions.
DEFAULT_MODEL_PRICING: list[tuple[str, tuple[float, float, float, float]]] = [
    # OpenAI / Codex families
    ('gpt-6', (2.50, 0.25, 2.50, 15.00)),
    ('gpt-5.4-mini', (0.75, 0.075, 0.75, 4.50)),
    ('gpt-5.4-nano', (0.20, 0.02, 0.20, 1.25)),
    ('gpt-5.4-pro', (15.00, 1.50, 15.00, 120.00)),
    ('gpt-5.4', (2.50, 0.25, 2.50, 15.00)),
    ('gpt-5.3', (2.00, 0.20, 2.00, 12.00)),
    ('gpt-5.2', (1.75, 0.175, 1.75, 14.00)),
    ('gpt-5.1', (1.25, 0.125, 1.25, 10.00)),
    ('gpt-5-mini', (0.25, 0.025, 0.25, 2.00)),
    ('gpt-5-nano', (0.05, 0.005, 0.05, 0.40)),
    ('gpt-5', (1.25, 0.125, 1.25, 10.00)),
    ('codex-mini', (1.50, 0.375, 1.50, 6.00)),
    ('o4-mini', (1.10, 0.275, 1.10, 4.40)),
    ('o3-pro', (20.00, 5.00, 20.00, 80.00)),
    ('o3-mini', (1.10, 0.55, 1.10, 4.40)),
    ('o3', (2.00, 0.50, 2.00, 8.00)),
    ('gpt-4.1-mini', (0.40, 0.10, 0.40, 1.60)),
    ('gpt-4.1-nano', (0.10, 0.025, 0.10, 0.40)),
    ('gpt-4.1', (2.00, 0.50, 2.00, 8.00)),
    ('gpt-4o-mini', (0.15, 0.075, 0.15, 0.60)),
    ('gpt-4o', (2.50, 1.25, 2.50, 10.00)),
    # Anthropic / Claude families
    ('claude-opus-5', (5.00, 0.50, 6.25, 25.00)),
    ('claude-fable', (5.00, 0.50, 6.25, 25.00)),
    ('claude-opus-4-6', (5.00, 0.50, 6.25, 25.00)),
    ('claude-opus-4-5', (5.00, 0.50, 6.25, 25.00)),
    ('claude-opus-4', (15.00, 1.50, 18.75, 75.00)),
    ('claude-sonnet-5', (3.00, 0.30, 3.75, 15.00)),
    ('claude-sonnet-4', (3.00, 0.30, 3.75, 15.00)),
    ('claude-3-7-sonnet', (3.00, 0.30, 3.75, 15.00)),
    ('claude-3-5-sonnet', (3.00, 0.30, 3.75, 15.00)),
    ('claude-haiku-4', (1.00, 0.10, 1.25, 5.00)),
    ('claude-3-5-haiku', (0.80, 0.08, 1.00, 4.00)),
    # Google / Gemini / Antigravity families
    ('gemini-4-neon', (1.25, 0.125, 1.25, 10.00)),
    ('gemini-4', (1.25, 0.125, 1.25, 10.00)),
    ('gemini-3-flash', (0.30, 0.03, 0.30, 2.50)),
    ('gemini-3', (1.25, 0.125, 1.25, 10.00)),
    ('gemini-2.5-flash', (0.30, 0.075, 0.30, 2.50)),
    ('gemini-2.5-pro', (1.25, 0.3125, 1.25, 10.00)),
    ('gemini-2.0-flash', (0.10, 0.025, 0.10, 0.40)),
    ('gemini-pro', (1.25, 0.125, 1.25, 10.00)),
    ('gemini-flash', (0.30, 0.03, 0.30, 2.50)),
    # Other common model families
    ('grok-4', (3.00, 0.75, 3.00, 15.00)),
    ('grok-3-mini', (0.30, 0.075, 0.30, 0.50)),
    ('grok-3', (3.00, 0.75, 3.00, 15.00)),
    ('deepseek-r1', (0.55, 0.14, 0.55, 2.19)),
    ('deepseek-chat', (0.27, 0.07, 0.27, 1.10)),
    ('deepseek', (0.27, 0.07, 0.27, 1.10)),
    ('kimi', (0.60, 0.15, 0.60, 2.50)),
    ('qwen', (0.40, 0.10, 0.40, 1.20)),
    ('glm', (0.50, 0.125, 0.50, 2.00)),
]

_CONTEXT_SUFFIX_RE = re.compile(r'\[[^\]]+\]$')
_DATE_SUFFIX_RE = re.compile(r'-20\d{6}$')


def analytics_config_path(home: Path | str | None = None) -> Path:
    return _rt.controls_dir(home) / 'analytics-config.json'


def usage_cache_path(home: Path | str | None = None) -> Path:
    return _rt.controls_dir(home) / 'usage-history-cache.json'


def _assert_local_storage(home: Path | str | None, target: Path) -> None:
    active = Path(home) if home is not None else _rt.default_hermes_home()
    for component in (active, target.parent, target):
        if component.is_symlink() or getattr(component, 'is_junction', lambda: False)():
            raise ValueError('Unsafe analytics storage path')
    if active.parent.name == 'profiles' and (active.parent.is_symlink() or getattr(active.parent, 'is_junction', lambda: False)()):
        raise ValueError('Unsafe analytics storage path')


def _profile_root(home: Path | str | None) -> tuple[Path, Path, str]:
    active = Path(home) if home is not None else _rt.default_hermes_home()
    if active.parent.name == 'profiles':
        return active.parent.parent, active, active.name
    return active, active, 'default'


def active_profile_name(home: Path | str | None = None) -> str:
    return _profile_root(home)[2]


def _safe_profile_db(home: Path) -> bool:
    """Reject linked components and DBs (including Windows junctions)."""
    paths = (home.parent, home, home / 'state.db') if home.parent.name == 'profiles' else (home, home / 'state.db')
    for path in paths:
        try:
            if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
                return False
        except (OSError, AttributeError):
            return False
    try:
        return home.is_dir() and (home / 'state.db').is_file()
    except OSError:
        return False


def _share_allowed(home: Path) -> bool:
    path = analytics_config_path(home)
    if any(item.is_symlink() or getattr(item, 'is_junction', lambda: False)() for item in (home, path.parent, path)):
        return False
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return True  # Existing profiles without a preference stay eligible.
    except (OSError, ValueError):
        return False
    return isinstance(raw, dict) and raw.get('share_usage', True) is True


def list_eligible_profiles(home: Path | str | None = None) -> dict[str, Any]:
    root, active, name = _profile_root(home)
    profiles = ['default'] if name == 'default' or _share_allowed(root) else []
    directory = root / 'profiles'
    if not directory.is_symlink() and not getattr(directory, 'is_junction', lambda: False)() and directory.is_dir():
        for child in sorted(directory.iterdir()):
            if (child.name.lower() != 'default' and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', child.name)
                    and _safe_profile_db(child) and child.resolve().parent == directory.resolve()
                    and _share_allowed(child)):
                profiles.append(child.name)
    if name not in profiles:
        profiles.append(name)
    return {'active_profile': name, 'profiles': profiles}


def public_analytics_config(home: Path | str | None, config: dict[str, Any]) -> dict[str, Any]:
    """Redact selections made private since the previous read without broadening the query."""
    visible = dict(config)
    selected = config.get('selected_profiles') or []
    if config.get('selection_unavailable') or (selected and not set(selected).issubset(list_eligible_profiles(home)['profiles'])):
        visible['selected_profiles'] = []
        visible['include_other_profiles'] = False
        visible['selection_unavailable'] = True
    return visible


def profile_scope(config: dict[str, Any]) -> str:
    if not config.get('include_other_profiles'):
        return 'active_profile'
    return 'selected_profiles' if config.get('selected_profiles') or config.get('selection_unavailable') else 'all_profiles'


def _allowed_profile_dbs(home: Path | str | None, config: dict[str, Any]) -> list[Path]:
    root, active, name = _profile_root(home)
    selected = config.get('selected_profiles', [])
    if config.get('selection_unavailable'):
        return []
    if not isinstance(selected, list) or any(not isinstance(n, str) for n in selected):
        return []
    if config.get('include_other_profiles') is not True:
        return [active / 'state.db'] if _safe_profile_db(active) else []
    eligible = list_eligible_profiles(home)['profiles']
    allowed = set(eligible)
    names = selected or eligible
    if selected and not allowed.issuperset(selected):
        return []
    result = []
    for candidate in names:
        if candidate not in allowed:
            continue
        target = root if candidate == 'default' else root / 'profiles' / candidate
        if candidate != name and not _share_allowed(target):
            continue
        if _safe_profile_db(target):
            result.append(target / 'state.db')
    return result


def default_analytics_config() -> dict[str, Any]:
    return {
        'enabled_sources': {k: True for k in SOURCE_META},
        'include_other_profiles': False,
        'selected_profiles': [],
        'share_usage': True,
        'budget_usd': 0.0,
        'retention_days': DEFAULT_RETENTION_DAYS,
        'custom_pricing': {},
        'model_aliases': {},
        'model_filter': {'mode': 'all', 'models': []},
    }


def normalize_analytics_config(raw: Any) -> dict[str, Any]:
    base = default_analytics_config()
    if not isinstance(raw, dict):
        return base

    # enabled_sources
    src_in = raw.get('enabled_sources')
    if isinstance(src_in, dict):
        for k in SOURCE_META:
            if k in src_in:
                base['enabled_sources'][k] = bool(src_in[k])

    # include_other_profiles: explicit boolean true only (off by default)
    base['include_other_profiles'] = raw.get('include_other_profiles') is True
    budget = raw.get('budget_usd')
    if type(budget) in (float, int) and 0 <= budget <= 1e9:
        base['budget_usd'] = float(budget)
    base['share_usage'] = raw.get('share_usage', True) is True
    selected = raw.get('selected_profiles', [])
    if isinstance(selected, list) and all(isinstance(n, str) for n in selected) and len(set(selected)) == len(selected):
        base['selected_profiles'] = selected
    elif 'selected_profiles' in raw:
        base['include_other_profiles'] = False
    if base['selected_profiles'] and not base['include_other_profiles']:
        base['selected_profiles'] = []

    # retention_days
    ret = raw.get('retention_days', DEFAULT_RETENTION_DAYS)
    if isinstance(ret, str) and ret.strip().lower() == 'unlimited':
        base['retention_days'] = 'unlimited'
    elif not isinstance(ret, bool):
        try:
            val = int(ret)
            if val >= 7:
                base['retention_days'] = min(val, 3650)
        except (TypeError, ValueError):
            pass

    # custom_pricing: {model_name: {input_per_m, cached_input_per_m, cache_write_per_m, output_per_m}}
    cp_in = raw.get('custom_pricing')
    if isinstance(cp_in, dict):
        clean_cp: dict[str, dict[str, float]] = {}
        for model_key, rates in cp_in.items():
            if not isinstance(model_key, str) or not model_key.strip() or not isinstance(rates, dict):
                continue
            mk = model_key.strip()[:120]
            entry: dict[str, float] = {}
            alias_fields = {
                'input_per_m': ('input_per_m', 'input'),
                'cached_input_per_m': ('cached_input_per_m', 'cached_input'),
                'cache_write_per_m': ('cache_write_per_m', 'cache_write'),
                'output_per_m': ('output_per_m', 'output'),
            }
            for field, candidates in alias_fields.items():
                val = None
                for cand in candidates:
                    if cand in rates and rates.get(cand) is not None:
                        val = rates.get(cand)
                        break
                if val is not None and not isinstance(val, bool):
                    try:
                        fval = float(val)
                        if fval >= 0.0 and fval <= 10000.0:
                            entry[field] = round(fval, 6)
                    except (TypeError, ValueError):
                        pass
            if entry:
                entry.setdefault('input_per_m', 0.0)
                entry.setdefault('cached_input_per_m', round(entry['input_per_m'] * 0.1, 6))
                entry.setdefault('cache_write_per_m', entry['input_per_m'])
                entry.setdefault('output_per_m', 0.0)
                clean_cp[mk] = entry
        base['custom_pricing'] = clean_cp

    # model_aliases: {raw_model: canonical_model}
    ma_in = raw.get('model_aliases')
    if isinstance(ma_in, dict):
        clean_ma: dict[str, str] = {}
        for src_m, dst_m in ma_in.items():
            if isinstance(src_m, str) and isinstance(dst_m, str) and src_m.strip() and dst_m.strip():
                clean_ma[src_m.strip()[:120]] = dst_m.strip()[:120]
        base['model_aliases'] = clean_ma

    # model_filter: {mode: 'all'|'include'|'exclude', models: [...]}
    mf_in = raw.get('model_filter')
    if isinstance(mf_in, dict):
        mode = str(mf_in.get('mode') or 'all').strip().lower()
        if mode not in ('all', 'include', 'exclude'):
            mode = 'all'
        models_raw = mf_in.get('models')
        models: list[str] = []
        if isinstance(models_raw, list):
            for m in models_raw:
                if isinstance(m, str) and m.strip() and m.strip() not in models:
                    models.append(m.strip()[:120])
        base['model_filter'] = {'mode': mode, 'models': models}

    return base


def read_analytics_config(home: Path | str | None = None) -> dict[str, Any]:
    path = analytics_config_path(home)
    _assert_local_storage(home, path)
    doc = _rt._read_json_unlocked(path, {})
    cfg = normalize_analytics_config(doc)
    selected = doc.get('selected_profiles', []) if isinstance(doc, dict) else []
    if isinstance(doc, dict) and doc.get('include_other_profiles') is True and selected != [] and (
            selected != cfg['selected_profiles'] or not set(selected).issubset(list_eligible_profiles(home)['profiles'])):
        # A nonempty invalid sentinel cannot turn into 'all' in source metadata.
        cfg['selected_profiles'] = ['']
        cfg['selection_unavailable'] = True
    return cfg


def write_analytics_config(home: Path | str | None, patch_doc: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(patch_doc, dict):
        raise ValueError('Invalid analytics configuration')
    budget = patch_doc.get('budget_usd', 0)
    if type(budget) not in (int, float) or not 0 <= budget <= 1e9:
        raise ValueError('Invalid report budget')
    if 'share_usage' in patch_doc and type(patch_doc['share_usage']) is not bool:
        raise ValueError('share_usage must be a boolean')
    if 'selected_profiles' in patch_doc:
        selected = patch_doc['selected_profiles']
        if (not isinstance(selected, list) or any(not isinstance(n, str) for n in selected)
                or len(set(selected)) != len(selected)):
            raise ValueError('Invalid selected_profiles')
    path = analytics_config_path(home)
    _assert_local_storage(home, path)
    with _rt.portable_file_lock(path, timeout=5.0):
        cur = normalize_analytics_config(_rt._read_json_unlocked(path, {}))
        if isinstance(patch_doc, dict):
            for key in ('enabled_sources', 'include_other_profiles', 'selected_profiles', 'share_usage', 'budget_usd', 'retention_days', 'custom_pricing', 'model_aliases', 'model_filter'):
                if key in patch_doc:
                    if key == 'enabled_sources' and isinstance(patch_doc[key], dict):
                        merged = dict(cur['enabled_sources'])
                        merged.update(patch_doc[key])
                        cur['enabled_sources'] = merged
                    elif key == 'include_other_profiles':
                        cur['include_other_profiles'] = patch_doc[key] is True
                    else:
                        cur[key] = patch_doc[key]
        if cur['include_other_profiles'] is not True:
            cur['selected_profiles'] = []
        if patch_doc.get('selected_profiles') and (not cur['include_other_profiles'] or not set(cur['selected_profiles']).issubset(list_eligible_profiles(home)['profiles'])):
            raise ValueError('Selected profile unavailable')
        cleaned = normalize_analytics_config(cur)
        cleaned['updated_at'] = _rt.now_iso()
        _rt._write_json_atomic(path, cleaned)
    return read_analytics_config(home)


def normalize_model_name(raw_model: str | None) -> str:
    if not isinstance(raw_model, str):
        return 'unknown'
    val = raw_model.strip()
    if not val:
        return 'unknown'
    # Strip provider prefixes like openai/ or anthropic/ for clean grouping
    if '/' in val:
        val = val.split('/', 1)[1].strip() or val
    val = _CONTEXT_SUFFIX_RE.sub('', val).strip()
    return val or 'unknown'


def lookup_model_pricing(
    model_name: str,
    custom_pricing: dict[str, dict[str, float]] | None = None,
) -> tuple[tuple[float, float, float, float] | None, str]:
    """Return ((input, cached_input, cache_write, output) USD/1M, pricing_source)."""
    clean = normalize_model_name(model_name)
    low = clean.lower()
    low_nodate = _DATE_SUFFIX_RE.sub('', low)
    if custom_pricing:
        for candidate in (model_name, clean, low, low_nodate):
            rates = custom_pricing.get(candidate)
            if isinstance(rates, dict):
                return (
                    (
                        float(rates.get('input_per_m', 0.0)),
                        float(rates.get('cached_input_per_m', 0.0)),
                        float(rates.get('cache_write_per_m', 0.0)),
                        float(rates.get('output_per_m', 0.0)),
                    ),
                    'custom',
                )
        for key, rates in custom_pricing.items():
            if isinstance(rates, dict) and key.lower() == low:
                return (
                    (
                        float(rates.get('input_per_m', 0.0)),
                        float(rates.get('cached_input_per_m', 0.0)),
                        float(rates.get('cache_write_per_m', 0.0)),
                        float(rates.get('output_per_m', 0.0)),
                    ),
                    'custom',
                )

    for prefix, tuple_rates in DEFAULT_MODEL_PRICING:
        if low == prefix or low.startswith(prefix) or low_nodate.startswith(prefix):
            return tuple_rates, 'default'
    return None, 'unpriced'


def compute_cost_usd(
    model_name: str,
    *,
    input_tokens: int,
    cached_input_tokens: int,
    cache_creation_tokens: int,
    output_tokens: int,
    custom_pricing: dict[str, dict[str, float]] | None = None,
    recorded_cost_usd: float | None = None,
) -> tuple[float, str]:
    rates, pricing_source = lookup_model_pricing(model_name, custom_pricing)
    if pricing_source == 'custom' and rates is not None:
        cost = (
            (input_tokens * rates[0])
            + (cached_input_tokens * rates[1])
            + (cache_creation_tokens * rates[2])
            + (output_tokens * rates[3])
        ) / 1_000_000.0
        return cost, 'custom'
    if recorded_cost_usd is not None and recorded_cost_usd > 0.0:
        return float(recorded_cost_usd), 'recorded'
    if rates is not None:
        cost = (
            (input_tokens * rates[0])
            + (cached_input_tokens * rates[1])
            + (cache_creation_tokens * rates[2])
            + (output_tokens * rates[3])
        ) / 1_000_000.0
        return cost, pricing_source
    return 0.0, 'unpriced'


def _parse_ts(raw: Any) -> float | None:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        val = float(raw)
        if val > 1e12:  # milliseconds
            val /= 1000.0
        if val > 946684800.0:  # after 2000-01-01
            return val
        return None
    if isinstance(raw, str) and raw.strip():
        s = raw.strip()
        if s.endswith('Z'):
            s = s[:-1] + '+00:00'
        try:
            return datetime.fromisoformat(s).timestamp()
        except ValueError:
            return None
    return None


def _resolve_tz(tz_name: str | None) -> tuple[Any, str]:
    if isinstance(tz_name, str) and tz_name.strip():
        name = tz_name.strip()
        if name.upper() == 'UTC':
            return timezone.utc, 'UTC'
        try:
            return ZoneInfo(name), name
        except ZoneInfoNotFoundError:
            pass
    env_tz = (os.environ.get('TZ') or '').strip()
    if env_tz:
        try:
            return ZoneInfo(env_tz), env_tz
        except ZoneInfoNotFoundError:
            pass
    local_tz = datetime.now().astimezone().tzinfo or timezone.utc
    label = getattr(local_tz, 'key', None) or str(local_tz) or 'UTC'
    return local_tz, label


def _empty_stats() -> dict[str, Any]:
    return {
        'input_tokens': 0,
        'cached_input_tokens': 0,
        'cache_creation_tokens': 0,
        'output_tokens': 0,
        'reasoning_tokens': 0,
        'recorded_cost_usd': 0.0,
        'turns': 0,
    }


def _add_stats(dst: dict[str, Any], delta: dict[str, Any]) -> None:
    dst['input_tokens'] += int(delta.get('input_tokens', 0) or 0)
    dst['cached_input_tokens'] += int(delta.get('cached_input_tokens', 0) or 0)
    dst['cache_creation_tokens'] += int(delta.get('cache_creation_tokens', 0) or 0)
    dst['output_tokens'] += int(delta.get('output_tokens', 0) or 0)
    dst['reasoning_tokens'] += int(delta.get('reasoning_tokens', 0) or 0)
    dst['recorded_cost_usd'] += float(delta.get('recorded_cost_usd', 0.0) or 0.0)
    dst['turns'] += int(delta.get('turns', 0) or 0)


def _hour_key_utc(ts: float) -> str:
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    return dt.strftime('%Y-%m-%dT%H')


# ---------------------------------------------------------------------------
# Source directory discovery (cross-platform, honors env overrides)
# ---------------------------------------------------------------------------

def _active_hermes_db_path(hermes_home: Path | str | None = None) -> Path:
    h_home = Path(hermes_home) if hermes_home is not None else _rt.default_hermes_home()
    return (h_home / 'state.db').resolve()


def _is_active_hermes_cache_key(fkey: str, active_db: Path) -> bool:
    if not fkey.startswith('hermes::'):
        return False
    raw_path = fkey[len('hermes::'):]
    if not raw_path:
        return False
    try:
        return Path(raw_path).resolve() == active_db
    except OSError:
        return raw_path == str(active_db)


def discover_source_locations(
    hermes_home: Path | str | None = None,
    user_home: Path | str | None = None,
    *,
    include_other_profiles: bool = False,
    selected_profiles: list[str] | None = None,
) -> dict[str, dict[str, Any]]:
    h_home = Path(hermes_home) if hermes_home is not None else _rt.default_hermes_home()
    u_home = Path(user_home) if user_home is not None else Path.home()
    allow_other_profiles = include_other_profiles is True

    # 1. Hermes Agent DBs (active profile only by default; sibling/root profiles opt-in)
    hermes_dbs: list[Path] = []
    seen_dbs: set[str] = set()

    def _add_db(p: Path) -> None:
        if _safe_profile_db(p.parent):
            rp = str(p.resolve())
            if rp not in seen_dbs:
                seen_dbs.add(rp)
                hermes_dbs.append(p)

    scope_cfg = {'include_other_profiles': allow_other_profiles, 'selected_profiles': selected_profiles or []}
    for db in _allowed_profile_dbs(h_home, scope_cfg):
        _add_db(db)

    # 2. Codex CLI
    codex_env = os.environ.get('CODEX_HOME', '').strip()
    codex_root = Path(codex_env).expanduser() if codex_env else (u_home / '.codex')
    codex_dirs: list[Path] = []
    for sub in ('sessions', 'archived_sessions'):
        d = codex_root / sub
        if d.is_dir():
            codex_dirs.append(d)
    # Also check saved CLI slot homes if they hold sessions
    slots_dir = _rt.controls_dir(h_home) / 'codex-cli-slots'
    if slots_dir.is_dir():
        for slot in sorted(slots_dir.iterdir()):
            for sub in ('sessions', 'archived_sessions'):
                d = slot / sub
                if d.is_dir():
                    codex_dirs.append(d)

    # 3. Claude Code
    claude_env = os.environ.get('CLAUDE_CONFIG_DIR', '').strip()
    claude_root = Path(claude_env).expanduser() if claude_env else (u_home / '.claude')
    claude_projects = claude_root / 'projects'

    # 4. OpenCode
    oc_env = os.environ.get('OPENCODE_DATA_DIR', '').strip()
    xdg_data = os.environ.get('XDG_DATA_HOME', '').strip()
    oc_root = Path(oc_env).expanduser() if oc_env else (Path(xdg_data).expanduser() / 'opencode' if xdg_data else u_home / '.local' / 'share' / 'opencode')

    # 5. Pi Agent
    pi_env = os.environ.get('PI_CODING_AGENT_DIR', '').strip()
    pi_root = Path(pi_env).expanduser() if pi_env else (u_home / '.pi' / 'agent')

    # 6. Grok Build
    grok_env = os.environ.get('GROK_HOME', '').strip()
    grok_root = Path(grok_env).expanduser() if grok_env else (u_home / '.grok')

    # 7. Antigravity CLI
    agy_env = os.environ.get('ANTIGRAVITY_DATA_DIR', '').strip()
    agy_root = Path(agy_env).expanduser() if agy_env else (u_home / '.gemini' / 'antigravity-cli')

    return {
        'hermes': {
            'installed': bool(hermes_dbs) or h_home.is_dir(),
            'paths': [str(p) for p in hermes_dbs],
            'dbs': hermes_dbs,
        },
        'codex': {
            'installed': codex_root.is_dir(),
            'paths': [str(d) for d in codex_dirs] if codex_dirs else ([str(codex_root)] if codex_root.is_dir() else []),
            'dirs': codex_dirs,
        },
        'claude': {
            'installed': claude_root.is_dir(),
            'paths': [str(claude_projects)] if claude_projects.is_dir() else ([str(claude_root)] if claude_root.is_dir() else []),
            'dirs': [claude_projects] if claude_projects.is_dir() else [],
        },
        'opencode': {
            'installed': oc_root.is_dir(),
            'paths': [str(oc_root)] if oc_root.is_dir() else [],
            'root': oc_root,
        },
        'pi': {
            'installed': pi_root.is_dir(),
            'paths': [str(pi_root)] if pi_root.is_dir() else [],
            'root': pi_root,
        },
        'grok': {
            'installed': grok_root.is_dir(),
            'paths': [str(grok_root)] if grok_root.is_dir() else [],
            'root': grok_root,
        },
        'antigravity': {
            'installed': agy_root.is_dir(),
            'paths': [str(agy_root)] if agy_root.is_dir() else [],
            'root': agy_root,
        },
    }


# ---------------------------------------------------------------------------
# Per-source parsers -> hourly UTC buckets: {hour_utc: {model: stats}}
# ---------------------------------------------------------------------------

def _parse_hermes_db_detailed(
    db_path: Path,
) -> tuple[dict[str, dict[str, dict[str, Any]]], dict[str, dict[str, dict[str, dict[str, Any]]]]]:
    """Read numeric usage counters + billing_provider slugs from Hermes state.db (never reads message text)."""
    hourly: dict[str, dict[str, dict[str, Any]]] = defaultdict(lambda: defaultdict(_empty_stats))
    by_provider_hourly: dict[str, dict[str, dict[str, dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(_empty_stats))
    )
    uri = f'file:{db_path}?mode=ro'
    con = sqlite3.connect(uri, uri=True, timeout=2.0)
    try:
        cur = con.cursor()
        tables = {row[0] for row in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        covered_sessions: set[str] = set()
        if 'session_model_usage' in tables:
            cols = {row[1] for row in cur.execute('PRAGMA table_info(session_model_usage)').fetchall()}
            has_first_seen = 'first_seen' in cols
            has_last_seen = 'last_seen' in cols
            has_recorded_at = 'recorded_at' in cols
            has_cache_read = 'cache_read_tokens' in cols
            has_cache_write = 'cache_write_tokens' in cols
            has_reasoning = 'reasoning_tokens' in cols
            has_cost = 'estimated_cost_usd' in cols
            has_calls = 'call_count' in cols
            has_api_calls = 'api_call_count' in cols
            has_provider = 'billing_provider' in cols
            first_col = 'first_seen' if has_first_seen else ('recorded_at' if has_recorded_at else 'NULL')
            last_col = 'last_seen' if has_last_seen else ('recorded_at' if has_recorded_at else first_col)
            calls_col = 'call_count' if has_calls else ('api_call_count' if has_api_calls else '1')
            q = (
                f'SELECT session_id, model, {first_col}, {last_col}, input_tokens, output_tokens, '
                + ('cache_read_tokens' if has_cache_read else '0') + ', '
                + ('cache_write_tokens' if has_cache_write else '0') + ', '
                + ('reasoning_tokens' if has_reasoning else '0') + ', '
                + ('estimated_cost_usd' if has_cost else '0.0') + ', '
                + calls_col + ', '
                + ('billing_provider' if has_provider else 'NULL')
                + ' FROM session_model_usage'
            )
            for row in cur.execute(q).fetchall():
                sid, model, first_s, last_s, inp, out, cr, cw, reas, cost, calls, bprov = row
                ts = _parse_ts(last_s) or _parse_ts(first_s)
                if ts is None:
                    continue
                inp_i = max(0, int(inp or 0))
                out_i = max(0, int(out or 0))
                cr_i = max(0, int(cr or 0))
                cw_i = max(0, int(cw or 0))
                reas_i = max(0, int(reas or 0))
                if inp_i == 0 and out_i == 0 and cr_i == 0 and cw_i == 0:
                    continue
                if sid:
                    covered_sessions.add(str(sid))
                hk = _hour_key_utc(ts)
                mk = normalize_model_name(str(model or 'unknown'))
                prov = str(bprov or '').strip().lower() or 'unattributed'
                stats_row = {
                    'input_tokens': inp_i,
                    'cached_input_tokens': cr_i,
                    'cache_creation_tokens': cw_i,
                    'output_tokens': out_i,
                    'reasoning_tokens': reas_i,
                    'recorded_cost_usd': max(0.0, float(cost or 0.0)),
                    'turns': max(1, int(calls or 1)),
                }
                _add_stats(hourly[hk][mk], stats_row)
                _add_stats(by_provider_hourly[hk][prov][mk], stats_row)
        if 'sessions' in tables:
            cols = {row[1] for row in cur.execute('PRAGMA table_info(sessions)').fetchall()}
            if {'id', 'model', 'started_at', 'input_tokens', 'output_tokens'}.issubset(cols):
                has_cr = 'cache_read_tokens' in cols
                has_cw = 'cache_write_tokens' in cols
                has_reas = 'reasoning_tokens' in cols
                has_cost = 'estimated_cost_usd' in cols
                has_ended = 'ended_at' in cols
                has_provider = 'billing_provider' in cols
                q = (
                    'SELECT id, model, started_at, '
                    + ('ended_at' if has_ended else 'started_at') + ', '
                    + 'input_tokens, output_tokens, '
                    + ('cache_read_tokens' if has_cr else '0') + ', '
                    + ('cache_write_tokens' if has_cw else '0') + ', '
                    + ('reasoning_tokens' if has_reas else '0') + ', '
                    + ('estimated_cost_usd' if has_cost else '0.0') + ', '
                    + ('billing_provider' if has_provider else 'NULL')
                    + ' FROM sessions WHERE (input_tokens > 0 OR output_tokens > 0)'
                )
                for row in cur.execute(q).fetchall():
                    sid, model, started_s, ended_s, inp, out, cr, cw, reas, cost, bprov = row
                    if sid and str(sid) in covered_sessions:
                        continue
                    ts = _parse_ts(ended_s) or _parse_ts(started_s)
                    if ts is None:
                        continue
                    inp_i = max(0, int(inp or 0))
                    out_i = max(0, int(out or 0))
                    cr_i = max(0, int(cr or 0))
                    cw_i = max(0, int(cw or 0))
                    reas_i = max(0, int(reas or 0))
                    hk = _hour_key_utc(ts)
                    mk = normalize_model_name(str(model or 'unknown'))
                    prov = str(bprov or '').strip().lower() or 'unattributed'
                    stats_row = {
                        'input_tokens': inp_i,
                        'cached_input_tokens': cr_i,
                        'cache_creation_tokens': cw_i,
                        'output_tokens': out_i,
                        'reasoning_tokens': reas_i,
                        'recorded_cost_usd': max(0.0, float(cost or 0.0)),
                        'turns': 1,
                    }
                    _add_stats(hourly[hk][mk], stats_row)
                    _add_stats(by_provider_hourly[hk][prov][mk], stats_row)
    finally:
        con.close()
    return (
        {hk: dict(models) for hk, models in hourly.items()},
        {hk: {p: dict(models) for p, models in provs.items()} for hk, provs in by_provider_hourly.items()},
    )


def _parse_hermes_db(db_path: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """Read numeric usage counters from Hermes state.db (never reads message text)."""
    hourly, _ = _parse_hermes_db_detailed(db_path)
    return hourly


def _parse_codex_jsonl(path: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """Parse one Codex rollout JSONL file using monotonic total_token_usage deltas."""
    hourly: dict[str, dict[str, dict[str, Any]]] = defaultdict(lambda: defaultdict(_empty_stats))
    current_model = 'codex-unknown'
    prev_total: dict[str, int] | None = None
    try:
        with path.open('r', encoding='utf-8', errors='replace') as fh:
            for line in fh:
                if 'token_count' not in line and 'turn_context' not in line and 'session_meta' not in line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                rtype = rec.get('type')
                payload = rec.get('payload')
                if not isinstance(payload, dict):
                    continue
                if rtype == 'turn_context':
                    m = payload.get('model')
                    if isinstance(m, str) and m.strip():
                        current_model = normalize_model_name(m)
                    continue
                if rtype == 'session_meta':
                    m = payload.get('model')
                    if isinstance(m, str) and m.strip():
                        current_model = normalize_model_name(m)
                    continue
                if rtype != 'event_msg' or payload.get('type') != 'token_count':
                    continue
                info = payload.get('info')
                if not isinstance(info, dict):
                    continue
                ts = _parse_ts(rec.get('timestamp'))
                if ts is None:
                    try:
                        ts = path.stat().st_mtime
                    except OSError:
                        continue
                total_u = info.get('total_token_usage')
                last_u = info.get('last_token_usage')
                delta_in_total = 0
                delta_cached = 0
                delta_cw = 0
                delta_out = 0
                delta_reas = 0
                if isinstance(total_u, dict) and any(k in total_u for k in ('input_tokens', 'output_tokens', 'total_tokens')):
                    cur_in = max(0, int(total_u.get('input_tokens') or 0))
                    cur_cached = max(0, int(total_u.get('cached_input_tokens') or 0))
                    cur_cw = max(0, int(total_u.get('cache_write_input_tokens') or 0))
                    cur_out = max(0, int(total_u.get('output_tokens') or 0))
                    cur_reas = max(0, int(total_u.get('reasoning_output_tokens') or 0))
                    if prev_total is None:
                        delta_in_total = cur_in
                        delta_cached = cur_cached
                        delta_cw = cur_cw
                        delta_out = cur_out
                        delta_reas = cur_reas
                    elif cur_in < prev_total['in'] or cur_out < prev_total['out']:
                        # Session counter reset — take current snapshot
                        delta_in_total = cur_in
                        delta_cached = cur_cached
                        delta_cw = cur_cw
                        delta_out = cur_out
                        delta_reas = cur_reas
                    else:
                        delta_in_total = max(0, cur_in - prev_total['in'])
                        delta_cached = max(0, cur_cached - prev_total['cached'])
                        delta_cw = max(0, cur_cw - prev_total['cw'])
                        delta_out = max(0, cur_out - prev_total['out'])
                        delta_reas = max(0, cur_reas - prev_total['reas'])
                    prev_total = {
                        'in': cur_in,
                        'cached': cur_cached,
                        'cw': cur_cw,
                        'out': cur_out,
                        'reas': cur_reas,
                    }
                elif isinstance(last_u, dict):
                    delta_in_total = max(0, int(last_u.get('input_tokens') or 0))
                    delta_cached = max(0, int(last_u.get('cached_input_tokens') or 0))
                    delta_cw = max(0, int(last_u.get('cache_write_input_tokens') or 0))
                    delta_out = max(0, int(last_u.get('output_tokens') or 0))
                    delta_reas = max(0, int(last_u.get('reasoning_output_tokens') or 0))
                else:
                    continue
                if delta_in_total == 0 and delta_out == 0 and delta_cached == 0 and delta_cw == 0:
                    continue
                # OpenAI Responses/Codex input_tokens includes cached_input_tokens.
                uncached_in = max(0, delta_in_total - delta_cached)
                hk = _hour_key_utc(ts)
                _add_stats(hourly[hk][current_model], {
                    'input_tokens': uncached_in,
                    'cached_input_tokens': delta_cached,
                    'cache_creation_tokens': delta_cw,
                    'output_tokens': delta_out,
                    'reasoning_tokens': delta_reas,
                    'recorded_cost_usd': 0.0,
                    'turns': 1,
                })
    except OSError:
        return {}
    return {hk: dict(models) for hk, models in hourly.items()}


def _parse_claude_jsonl(path: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """Parse one Claude Code project JSONL file, deduplicating streaming chunks by message.id."""
    by_msg: dict[str, tuple[float, str, dict[str, Any]]] = {}
    anon_idx = 0
    try:
        with path.open('r', encoding='utf-8', errors='replace') as fh:
            for line in fh:
                if '"usage"' not in line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                msg = rec.get('message')
                if not isinstance(msg, dict):
                    continue
                usage = msg.get('usage')
                if not isinstance(usage, dict):
                    continue
                raw_model = msg.get('model')
                if not isinstance(raw_model, str) or not raw_model.strip() or raw_model.startswith('<'):
                    continue
                ts = _parse_ts(rec.get('timestamp'))
                if ts is None:
                    try:
                        ts = path.stat().st_mtime
                    except OSError:
                        continue
                inp = max(0, int(usage.get('input_tokens') or 0))
                cr = max(0, int(usage.get('cache_read_input_tokens') or 0))
                cw = max(0, int(usage.get('cache_creation_input_tokens') or 0))
                out = max(0, int(usage.get('output_tokens') or 0))
                details = usage.get('output_tokens_details')
                reas = max(0, int(details.get('thinking_tokens') or 0)) if isinstance(details, dict) else 0
                if inp == 0 and cr == 0 and cw == 0 and out == 0:
                    continue
                msg_id = str(msg.get('id') or rec.get('requestId') or '').strip()
                if not msg_id:
                    anon_idx += 1
                    msg_id = f'_anon_{anon_idx}'
                stats = {
                    'input_tokens': inp,
                    'cached_input_tokens': cr,
                    'cache_creation_tokens': cw,
                    'output_tokens': out,
                    'reasoning_tokens': reas,
                    'recorded_cost_usd': 0.0,
                    'turns': 1,
                }
                prev = by_msg.get(msg_id)
                if prev is None:
                    by_msg[msg_id] = (ts, normalize_model_name(raw_model), stats)
                else:
                    # Keep chunk with highest output_tokens (final streaming frame)
                    p_stats = prev[2]
                    if (out, inp + cr + cw) >= (p_stats['output_tokens'], p_stats['input_tokens'] + p_stats['cached_input_tokens'] + p_stats['cache_creation_tokens']):
                        by_msg[msg_id] = (ts, normalize_model_name(raw_model), stats)
    except OSError:
        return {}
    hourly: dict[str, dict[str, dict[str, Any]]] = defaultdict(lambda: defaultdict(_empty_stats))
    for ts, model, stats in by_msg.values():
        _add_stats(hourly[_hour_key_utc(ts)][model], stats)
    return {hk: dict(models) for hk, models in hourly.items()}


def _parse_generic_jsonl(path: Path, default_model: str = 'unknown') -> dict[str, dict[str, dict[str, Any]]]:
    """Parse generic JSONL transcripts (Pi, Grok, Antigravity) with usage dicts."""
    hourly: dict[str, dict[str, dict[str, Any]]] = defaultdict(lambda: defaultdict(_empty_stats))
    try:
        with path.open('r', encoding='utf-8', errors='replace') as fh:
            for line in fh:
                if 'tokens' not in line and 'usage' not in line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                usage = rec.get('usage')
                msg = rec.get('message')
                if not isinstance(usage, dict) and isinstance(msg, dict):
                    usage = msg.get('usage')
                if not isinstance(usage, dict):
                    continue
                ts = _parse_ts(rec.get('timestamp') or rec.get('created_at') or (msg.get('timestamp') if isinstance(msg, dict) else None))
                if ts is None:
                    try:
                        ts = path.stat().st_mtime
                    except OSError:
                        continue
                model = rec.get('model') or (msg.get('model') if isinstance(msg, dict) else None) or default_model
                inp = max(0, int(usage.get('input_tokens') or usage.get('prompt_tokens') or usage.get('input') or 0))
                cr = max(0, int(usage.get('cached_input_tokens') or usage.get('cache_read_input_tokens') or usage.get('cacheRead') or 0))
                cw = max(0, int(usage.get('cache_creation_input_tokens') or usage.get('cacheWrite') or 0))
                out = max(0, int(usage.get('output_tokens') or usage.get('completion_tokens') or usage.get('output') or 0))
                reas = max(0, int(usage.get('reasoning_tokens') or usage.get('reasoning_output_tokens') or 0))
                if inp == 0 and cr == 0 and cw == 0 and out == 0:
                    continue
                cost = 0.0
                raw_cost = usage.get('cost')
                if isinstance(raw_cost, dict) and raw_cost.get('total') is not None:
                    try:
                        cost = max(0.0, float(raw_cost['total']))
                    except (TypeError, ValueError):
                        cost = 0.0
                elif isinstance(raw_cost, (int, float)):
                    cost = max(0.0, float(raw_cost))
                hk = _hour_key_utc(ts)
                _add_stats(hourly[hk][normalize_model_name(str(model))], {
                    'input_tokens': inp,
                    'cached_input_tokens': cr,
                    'cache_creation_tokens': cw,
                    'output_tokens': out,
                    'reasoning_tokens': reas,
                    'recorded_cost_usd': cost,
                    'turns': 1,
                })
    except OSError:
        return {}
    return {hk: dict(models) for hk, models in hourly.items()}


def _parse_opencode_dir(root: Path) -> list[tuple[Path, str]]:
    files: list[tuple[Path, str]] = []
    db_file = root / 'opencode.db'
    if db_file.is_file():
        files.append((db_file, 'opencode_db'))
    msg_dir = root / 'storage' / 'message'
    if msg_dir.is_dir():
        for p in msg_dir.rglob('*.json'):
            if p.is_file():
                files.append((p, 'opencode_json'))
    return files


def _parse_opencode_json(path: Path) -> dict[str, dict[str, dict[str, Any]]]:
    try:
        rec = json.loads(path.read_text(encoding='utf-8', errors='replace'))
    except (OSError, ValueError):
        return {}
    if not isinstance(rec, dict):
        return {}
    tokens = rec.get('tokens')
    if not isinstance(tokens, dict):
        return {}
    ts = _parse_ts((rec.get('time') or {}).get('completed') if isinstance(rec.get('time'), dict) else rec.get('timestamp'))
    if ts is None:
        try:
            ts = path.stat().st_mtime
        except OSError:
            return {}
    raw_cache_tok = tokens.get('cache')
    cache: dict[str, Any] = raw_cache_tok if isinstance(raw_cache_tok, dict) else {}
    inp = max(0, int(tokens.get('input') or 0))
    out = max(0, int(tokens.get('output') or 0))
    reas = max(0, int(tokens.get('reasoning') or 0))
    cr = max(0, int(cache.get('read') or 0))
    cw = max(0, int(cache.get('write') or 0))
    if inp == 0 and out == 0 and cr == 0 and cw == 0:
        return {}
    model = normalize_model_name(str(rec.get('modelID') or rec.get('model') or 'opencode-unknown'))
    hk = _hour_key_utc(ts)
    return {hk: {model: {
        'input_tokens': inp,
        'cached_input_tokens': cr,
        'cache_creation_tokens': cw,
        'output_tokens': out,
        'reasoning_tokens': reas,
        'recorded_cost_usd': max(0.0, float(rec.get('cost') or 0.0)),
        'turns': 1,
    }}}


# ---------------------------------------------------------------------------
# Incremental 92-day local retention cache
# ---------------------------------------------------------------------------

def _discover_source_files(locations: dict[str, dict[str, Any]]) -> dict[str, list[tuple[Path, str]]]:
    out: dict[str, list[tuple[Path, str]]] = {k: [] for k in SOURCE_META}
    # Hermes
    for db in locations['hermes'].get('dbs') or []:
        out['hermes'].append((db, 'hermes_db'))
    # Codex
    seen_codex: set[str] = set()
    for d in locations['codex'].get('dirs') or []:
        for p in sorted(d.rglob('*.jsonl')):
            rp = str(p.resolve())
            if rp not in seen_codex:
                seen_codex.add(rp)
                out['codex'].append((p, 'codex_jsonl'))
    # Claude
    seen_claude: set[str] = set()
    for d in locations['claude'].get('dirs') or []:
        for p in sorted(d.rglob('*.jsonl')):
            rp = str(p.resolve())
            if rp not in seen_claude:
                seen_claude.add(rp)
                out['claude'].append((p, 'claude_jsonl'))
    # OpenCode
    if locations['opencode']['installed']:
        out['opencode'].extend(_parse_opencode_dir(locations['opencode']['root']))
    # Pi
    if locations['pi']['installed']:
        pdir = locations['pi']['root'] / 'sessions'
        if pdir.is_dir():
            for p in sorted(pdir.rglob('*.jsonl')):
                out['pi'].append((p, 'generic_jsonl'))
    # Grok
    if locations['grok']['installed']:
        gdir = locations['grok']['root'] / 'sessions'
        if gdir.is_dir():
            for p in sorted(gdir.rglob('*.jsonl')):
                out['grok'].append((p, 'generic_jsonl'))
    # Antigravity
    if locations['antigravity']['installed']:
        adir = locations['antigravity']['root']
        for sub in ('sessions', 'logs'):
            sd = adir / sub
            if sd.is_dir():
                for p in sorted(sd.rglob('*.jsonl')):
                    out['antigravity'].append((p, 'generic_jsonl'))
    return out


def _parse_file_by_kind(path: Path, kind: str) -> dict[str, dict[str, dict[str, Any]]]:
    if kind == 'hermes_db':
        return _parse_hermes_db(path)
    if kind == 'codex_jsonl':
        return _parse_codex_jsonl(path)
    if kind == 'claude_jsonl':
        return _parse_claude_jsonl(path)
    if kind == 'opencode_json':
        return _parse_opencode_json(path)
    if kind == 'generic_jsonl':
        return _parse_generic_jsonl(path)
    return {}


def _prune_cache_entries(
    cache_files: dict[str, dict[str, Any]],
    retention_days: int | str,
    now_ts: float,
) -> None:
    """Prune hourly buckets older than retention_days while preserving archived files within retention."""
    if retention_days == 'unlimited':
        return
    try:
        days = int(retention_days)
    except (TypeError, ValueError):
        days = DEFAULT_RETENTION_DAYS
    cutoff_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc) - timedelta(days=days)
    cutoff_hour = cutoff_dt.strftime('%Y-%m-%dT%H')
    to_delete: list[str] = []
    for fkey, entry in cache_files.items():
        hourly = entry.get('hourly')
        if not isinstance(hourly, dict):
            to_delete.append(fkey)
            continue
        for hk in list(hourly.keys()):
            if hk < cutoff_hour:
                hourly.pop(hk, None)
        by_prov = entry.get('by_provider_hourly')
        if isinstance(by_prov, dict):
            for hk in list(by_prov.keys()):
                if hk < cutoff_hour:
                    by_prov.pop(hk, None)
        if not hourly and entry.get('archived'):
            to_delete.append(fkey)
    for fkey in to_delete:
        cache_files.pop(fkey, None)


_KNOWN_PROVIDER_LABELS: dict[str, str] = {
    'openai-codex': 'OpenAI Codex',
    'anthropic': 'Anthropic',
    'openrouter': 'OpenRouter',
    'ollama-cloud': 'Ollama Cloud',
    'antigravity-subscription-directsdk': 'Antigravity Subscription DirectSDK',
    'claude-subscription-directsdk-experimental': 'Claude Code (subscription)',
    'google-ai-ultra': 'Google AI Ultra plan',
    'gemini': 'Gemini API key',
    'unattributed': 'Hermes (unattributed)',
}


def _discover_installed_hermes_providers(hermes_home: Path | str | None = None) -> dict[str, dict[str, Any]]:
    """Discover installed Hermes model-provider plugins & linked credential-pool providers (public APIs only)."""
    found: dict[str, dict[str, Any]] = {}
    try:
        from providers import list_providers, provider_source
        from providers.base import ProviderProfile
        for prof in list_providers():
            slug = str(getattr(prof, 'name', '') or '').strip().lower()
            if not slug:
                continue
            try:
                src = provider_source(slug)
            except Exception:
                src = None
            if src != 'user':
                continue
            display = str(getattr(prof, 'display_name', '') or '').strip() or _KNOWN_PROVIDER_LABELS.get(slug) or slug
            found[slug] = {
                'id': slug,
                'label': display,
                'installed': True,
                'plugin_source': src,
                'has_usage_hook': type(prof).fetch_account_usage is not ProviderProfile.fetch_account_usage,
            }
    except Exception:
        pass
    try:
        from agent.credential_pool import read_credential_pool
        raw_pool = read_credential_pool()
        if isinstance(raw_pool, dict):
            for prov, rows in raw_pool.items():
                slug = str(prov or '').strip().lower()
                if not slug or not isinstance(rows, list) or not rows:
                    continue
                if slug not in found:
                    found[slug] = {
                        'id': slug,
                        'label': _KNOWN_PROVIDER_LABELS.get(slug) or slug,
                        'installed': True,
                        'plugin_source': 'credential_pool',
                        'has_usage_hook': slug in ('openai-codex', 'anthropic', 'openrouter'),
                    }
    except Exception:
        pass
    return found


def _provider_display_label(slug: str, discovered: dict[str, dict[str, Any]]) -> str:
    clean = str(slug or '').strip().lower() or 'unattributed'
    if clean in discovered and discovered[clean].get('label'):
        return str(discovered[clean]['label'])
    if clean in _KNOWN_PROVIDER_LABELS:
        return _KNOWN_PROVIDER_LABELS[clean]
    try:
        from providers import get_provider_profile
        prof = get_provider_profile(clean)
        if prof is not None:
            disp = str(getattr(prof, 'display_name', '') or '').strip()
            if disp:
                return disp
    except Exception:
        pass
    return clean.replace('-', ' ').replace('_', ' ').title()


def refresh_and_load_cache(
    hermes_home: Path | str | None = None,
    *,
    user_home: Path | str | None = None,
    config: dict[str, Any] | None = None,
    force_refresh: bool = False,
    now_ts: float | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[str, int]]:
    """Incrementally scan enabled machine sources and update the 92-day local retention cache."""
    cfg = config if config is not None else read_analytics_config(hermes_home)
    ts = time.time() if now_ts is None else float(now_ts)
    allow_other_profiles = cfg.get('include_other_profiles') is True
    allowed_hermes_dbs = {str(p.resolve()) for p in _allowed_profile_dbs(hermes_home, cfg)}
    locations = discover_source_locations(
        hermes_home,
        user_home=user_home,
        include_other_profiles=allow_other_profiles,
        selected_profiles=cfg.get('selected_profiles'),
    )
    source_files = _discover_source_files(locations)
    cpath = usage_cache_path(hermes_home)
    _assert_local_storage(hermes_home, cpath)

    with _rt.portable_file_lock(cpath, timeout=10.0):
        raw_cache = _rt._read_json_unlocked(cpath, {})
        if not isinstance(raw_cache, dict) or raw_cache.get('version') != ANALYTICS_CONTRACT_VERSION:
            raw_cache = {'version': ANALYTICS_CONTRACT_VERSION, 'files': {}}
        raw_files = raw_cache.get('files')
        cache_files: dict[str, dict[str, Any]] = raw_files if isinstance(raw_files, dict) else {}
        raw_cache['files'] = cache_files

        seen_keys: set[str] = set()
        files_scanned_by_source: dict[str, int] = {k: 0 for k in SOURCE_META}
        dirty = False

        for src_id, items in source_files.items():
            if not cfg['enabled_sources'].get(src_id, True):
                continue
            files_scanned_by_source[src_id] = len(items)
            for path, kind in items:
                try:
                    st = path.stat()
                except OSError:
                    continue
                fkey = f'{src_id}::{path.resolve()}'
                seen_keys.add(fkey)
                existing = cache_files.get(fkey)
                mtime_ns = int(getattr(st, 'st_mtime_ns', int(st.st_mtime * 1e9)))
                size = int(st.st_size)
                needs_prov_upgrade = (kind == 'hermes_db') and (not isinstance(existing, dict) or not isinstance(existing.get('by_provider_hourly'), dict))
                if (
                    not force_refresh
                    and not needs_prov_upgrade
                    and isinstance(existing, dict)
                    and existing.get('mtime_ns') == mtime_ns
                    and existing.get('size') == size
                    and isinstance(existing.get('hourly'), dict)
                ):
                    if existing.get('archived'):
                        existing['archived'] = False
                        dirty = True
                    continue
                if kind == 'hermes_db':
                    hourly, by_provider_hourly = _parse_hermes_db_detailed(path)
                    cache_files[fkey] = {
                        'source': src_id,
                        'mtime_ns': mtime_ns,
                        'size': size,
                        'archived': False,
                        'hourly': hourly,
                        'by_provider_hourly': by_provider_hourly,
                    }
                else:
                    hourly = _parse_file_by_kind(path, kind)
                    cache_files[fkey] = {
                        'source': src_id,
                        'mtime_ns': mtime_ns,
                        'size': size,
                        'archived': False,
                        'hourly': hourly,
                    }
                dirty = True

        # Retain previously scanned files that were rotated/pruned on disk (e.g. Claude 30-day cleanup)
        # for up to retention_days so 90-day analytics stay intact, while immediately dropping
        # out-of-scope sibling/root Hermes profile DBs when cross-profile analytics is disabled.
        for fkey, entry in list(cache_files.items()):
            if str(fkey).startswith('hermes::') and str(fkey).removeprefix('hermes::') not in allowed_hermes_dbs:
                cache_files.pop(fkey, None)
                dirty = True
                continue
            if fkey not in seen_keys and isinstance(entry, dict):
                src_id = str(entry.get('source') or '')
                if src_id == 'hermes' and fkey.removeprefix('hermes::') not in allowed_hermes_dbs:
                    cache_files.pop(fkey, None)
                    dirty = True
                    continue
                if cfg['enabled_sources'].get(src_id, True) and not entry.get('archived'):
                    entry['archived'] = True
                    dirty = True

        _prune_cache_entries(cache_files, cfg['retention_days'], ts)
        if dirty or not cpath.exists():
            raw_cache['updated_at'] = _rt.now_iso()
            _rt._write_json_atomic(cpath, raw_cache)

    return raw_cache, locations, files_scanned_by_source


# ---------------------------------------------------------------------------
# Public query API: build_usage_summary
# ---------------------------------------------------------------------------

def _parse_iso_date(raw: str | None, field_name: str) -> date:
    if not isinstance(raw, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw.strip()):
        raise ValueError(f'{field_name} must be a valid YYYY-MM-DD date.')
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as err:
        raise ValueError(f'Invalid {field_name} {raw!r}: {err}') from None


def limit_forecast(label, used, resets_at, now=None):
    """Linear projection for known fixed windows, only when depletion precedes reset."""
    duration = {'5h': 5, '5hour': 5, '5hours': 5, 'weekly': 168, '7d': 168, '7days': 168}.get(
        re.sub(r'[ -]', '', str(label).strip().lower()))
    if not duration or type(used) not in (int, float) or not 0 < used < 100:
        return None
    try:
        reset = datetime.fromisoformat(str(resets_at).replace('Z', '+00:00'))
        if reset.tzinfo is None:
            return None
        reset = reset.astimezone(timezone.utc)
        now = now or datetime.now(timezone.utc)
        start = reset - timedelta(hours=duration)
        if start + timedelta(minutes=5) <= now < reset:
            projection = start + (now - start) * (100 / used)
            if projection < reset:
                return projection.isoformat()
    except (ValueError, TypeError, OverflowError, OSError):
        pass
    return None


def account_options(home, inventory):
    rows = []
    for p in inventory.get('providers', []):
        provider = str(p.get('provider') or '')
        for item in p.get('accounts') or []:
            key = str(item.get('id') or item.get('key') or '')
            if key and provider:
                rows.append({'provider': provider, 'id': key,
                             'provider_label': p.get('display_name') or p.get('label') or provider,
                             'label': item.get('label') or key})
    return {'active_profile': active_profile_name(home), 'accounts': rows}


def require_account(options, provider, account):
    if not any(row['provider'] == provider and row['id'] == account for row in options['accounts']):
        raise ValueError('Choose an account from the active provider and profile.')


def _account_tag(provider, account):
    import hashlib
    return hashlib.sha256(json.dumps([provider, account]).encode()).hexdigest()


def _account_db(home):
    path = analytics_config_path(home).with_name('account-hours.sqlite3')
    _assert_local_storage(home, path)
    if path.exists() and path.stat().st_nlink != 1:
        raise ValueError('Unsafe account storage path')
    return path


def _cutoff(ts, cfg):
    retention = cfg['retention_days']
    return '' if retention == 'unlimited' else _hour_key_utc(ts - int(retention) * 86400)


def _observations(home, provider, account, cutoff):
    from contextlib import closing
    path = _account_db(home)
    hourly = {}
    if path.is_file():
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            for hour, model, i, cr, cw, o, reasoning, turns in db.execute(
                'SELECT hour, model, i, cached, writes, o, reasoning, turns FROM hours WHERE tag=? AND hour>=?',
                (_account_tag(provider, account), cutoff)):
                hourly.setdefault(hour, {}).setdefault(provider, {})[model] = {
                    'input_tokens': i, 'cached_input_tokens': cr, 'cache_creation_tokens': cw,
                    'output_tokens': o, 'reasoning_tokens': reasoning, 'turns': turns}
    return {'source': 'hermes', 'by_provider_hourly': hourly}


def _workbook(rows):
    """Minimal OOXML with numeric cells and inert inline strings (no formulas)."""
    import io
    import zipfile
    from html import escape
    pkg = 'http://schemas.openxmlformats.org/package/2006'
    doc = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    sheet = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    mime = 'application/vnd.openxmlformats-officedocument.spreadsheetml.'
    def rel(kind, target):
        return f'<Relationships xmlns="{pkg}/relationships"><Relationship Id="rId1" Type="{doc}/{kind}" Target="{target}"/></Relationships>'
    def cell(value):
        if type(value) in (float, int):
            return f'<c><v>{value}</v></c>'
        return f'<c t="inlineStr"><is><t>{escape(str(value))}</t></is></c>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', f'<Types xmlns="{pkg}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/xl/workbook.xml" ContentType="{mime}sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="{mime}worksheet+xml"/></Types>')
        z.writestr('_rels/.rels', rel('officeDocument', 'xl/workbook.xml'))
        z.writestr('xl/_rels/workbook.xml.rels', rel('worksheet', 'worksheets/sheet1.xml'))
        z.writestr('xl/workbook.xml', f'<workbook xmlns="{sheet}" xmlns:r="{doc}"><sheets><sheet name="Usage" sheetId="1" r:id="rId1"/></sheets></workbook>')
        data = ''.join('<row>' + ''.join(map(cell, row)) + '</row>' for row in rows)
        z.writestr('xl/worksheets/sheet1.xml', f'<worksheet xmlns="{sheet}"><sheetData>{data}</sheetData></worksheet>')
    return buf.getvalue()


def stage_report(home, report):
    """Private staging area for native Desktop save dialogs. No caller-supplied path."""
    import base64
    import tempfile
    path = analytics_config_path(home)
    _assert_local_storage(home, path)
    folder = path.parent / 'exports'
    _assert_local_storage(home, folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    prior = sorted((p for p in folder.iterdir() if re.fullmatch(r'usage-[a-zA-Z0-9_-]+[.](?:csv|xlsx)', p.name)
                    and not p.is_symlink() and p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    for i, old in enumerate(prior):
        if i >= 9 or old.stat().st_mtime < time.time() - 86400:
            old.unlink(missing_ok=True)
    ext = Path(report['filename']).suffix
    with tempfile.NamedTemporaryFile(prefix='usage-', suffix=ext, dir=folder, delete=False) as out:
        out.write(base64.b64decode(report['base64']))
    return {'stored_path': str(Path(out.name).absolute()), 'filename': report['filename']}


def export_report(summary, fmt):
    import base64
    import csv
    import io
    if fmt not in ('csv', 'xlsx'):
        raise ValueError('Choose csv or xlsx.')
    if summary['account_attribution'] == 'unavailable':
        raise ValueError('No attributable account history to export.')
    rows = [['Breakdown', 'Name', 'Tokens', 'USD', 'Attribution', 'Timezone', 'Retention clipped']]
    def append(kind, name, row):
        text = re.sub(r'[\x00-\x1f\ud800-\udfff\ufffe\uffff]', ' ', str(name))[:1000]
        rows.append([kind, text, row['total_tokens'], row['cost_usd'], summary['account_attribution'], summary['time_zone'], str(summary['retention_clipped'])])
    append('Total', summary['start_date'] + ' to ' + summary['end_date'], summary['totals'])
    for kind, field, items in [('Period (UTC if hourly)', 'key', summary['buckets']), ('Model', 'model', summary['by_model']), ('Hermes profile', 'profile', summary['insights']['by_profile'])]:
        for row in items:
            append(kind, row[field], row)
    if fmt == 'csv':
        out = io.StringIO(newline='')
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        for row in rows:
            writer.writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(('=', '+', '-', '@')) else v for v in row])
        payload, mime = out.getvalue().encode('utf-8-sig'), 'text/csv'
    else:
        payload, mime = _workbook(rows), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    return {'filename': f"usage-{summary['start_date']}-{summary['end_date']}.{fmt}", 'mime': mime,
            'base64': base64.b64encode(payload).decode('ascii')}

def build_usage_summary(
    hermes_home: Path | str | None = None,
    *,
    user_home: Path | str | None = None,
    window: str = '30d',
    start_date: str | None = None,
    end_date: str | None = None,
    tz: str | None = None,
    source_filter: str | None = None,
    provider_filter: str | None = None,
    account_filter: str | None = None,
    refresh: bool = False,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Compute T3 Code-grade cost, token & cache analytics summary for 24h / 7d / 30d / 90d / ytd / custom."""
    t0 = time.monotonic()
    win = window.strip().lower() if isinstance(window, str) else '30d'
    if win not in VALID_WINDOWS:
        raise ValueError(f'Invalid analytics window {window!r}. Expected one of {VALID_WINDOWS}.')

    ts = time.time() if now_ts is None else float(now_ts)
    tz_obj, tz_label = _resolve_tz(tz)
    now_local = datetime.fromtimestamp(ts, tz=tz_obj)
    resolution = 'hourly' if win == '24h' else 'daily'
    bucket_keys: list[str] = []
    bucket_labels: dict[str, str] = {}
    if resolution == 'hourly':
        end_hour = datetime.fromtimestamp(ts, timezone.utc).replace(minute=0, second=0, microsecond=0)
        start_dt = end_hour - timedelta(hours=23)
        start_day = start_dt.astimezone(tz_obj).date()
        end_day = now_local.date()
        for i in range(24):
            dt_i = start_dt + timedelta(hours=i)
            # DST-safe UTC hour key for lookup, local label for display
            bk = dt_i.astimezone(timezone.utc).strftime('%Y-%m-%dT%H')
            bucket_keys.append(bk)
            bucket_labels[bk] = dt_i.astimezone(tz_obj).strftime('%H:%M')
        since_utc_hour = bucket_keys[0]
        until_utc_hour = bucket_keys[-1]
    else:
        if win == 'custom':
            if not start_date or not end_date:
                raise ValueError('Custom window requires both start_date and end_date in YYYY-MM-DD format.')
            start_day = _parse_iso_date(start_date, 'start_date')
            end_day = _parse_iso_date(end_date, 'end_date')
            if start_day.year < 1000 or end_day.year == 9999:
                raise ValueError('Date outside supported range')
            if start_day > end_day:
                raise ValueError('start_date must be on or before end_date.')
            num_days = (end_day - start_day).days + 1
            if num_days > MAX_CUSTOM_RANGE_DAYS:
                raise ValueError(f'Custom range cannot exceed {MAX_CUSTOM_RANGE_DAYS} days.')
        elif win == 'ytd':
            end_day = now_local.date()
            start_day = date(end_day.year, 1, 1)
            num_days = (end_day - start_day).days + 1
        else:
            num_days = {'7d': 7, '30d': 30, '90d': 90}[win]
            end_day = now_local.date()
            start_day = end_day - timedelta(days=num_days - 1)
        label_fmt = '%b %d, %Y' if start_day.year != end_day.year else '%b %d'
        for i in range(num_days):
            d_i = start_day + timedelta(days=i)
            bk = d_i.isoformat()
            bucket_keys.append(bk)
            bucket_labels[bk] = d_i.strftime(label_fmt)
        # Wide UTC bounds covering full local start_day..end_day across any timezone offset
        since_utc_hour = (datetime(start_day.year, start_day.month, start_day.day, tzinfo=timezone.utc) - timedelta(hours=14)).strftime('%Y-%m-%dT%H')
        until_utc_hour = (datetime(end_day.year, end_day.month, end_day.day, 23, tzinfo=timezone.utc) + timedelta(hours=14)).strftime('%Y-%m-%dT%H')

    cfg = read_analytics_config(hermes_home)
    if account_filter is not None and (not account_filter or not provider_filter or provider_filter.strip().lower() in ('', 'all')
                                       or source_filter != 'hermes' or cfg.get('include_other_profiles') is True):
        raise ValueError('Choose the active profile, Hermes source, and account provider.')
    cache, locations, files_scanned = refresh_and_load_cache(
        hermes_home,
        user_home=user_home,
        config=cfg,
        force_refresh=refresh,
        now_ts=ts,
    )

    if resolution == 'hourly':
        prev_start = (start_dt - timedelta(hours=24)).astimezone(tz_obj).date()
        prev_end = (start_dt - timedelta(hours=1)).astimezone(tz_obj).date()
        prev_first = (start_dt - timedelta(hours=24)).strftime('%Y-%m-%dT%H')
        prev_last = (start_dt - timedelta(hours=1)).strftime('%Y-%m-%dT%H')
        prev_since = prev_first
    else:
        prev_start = start_day - timedelta(days=num_days)
        prev_end = start_day - timedelta(days=1)
        prev_first, prev_last = prev_start.isoformat(), prev_end.isoformat()
        prev_since = (datetime.combine(prev_start, datetime.min.time(), timezone.utc) - timedelta(hours=14)).strftime('%Y-%m-%dT%H')
    previous = {'start_date': prev_start.isoformat(), 'end_date': prev_end.isoformat(),
                'total_tokens': 0, 'cost_usd': 0.0, 'retention_clipped': False}
    profile_totals = defaultdict(lambda: {'total_tokens': 0, 'cost_usd': 0.0})
    bucket_set = set(bucket_keys)
    aliases = cfg['model_aliases']
    custom_pricing = cfg['custom_pricing']
    mfilter = cfg['model_filter']
    filter_mode = mfilter['mode']
    filter_set = {m.lower() for m in mfilter['models']}
    src_filter_clean = source_filter.strip().lower() if isinstance(source_filter, str) and source_filter.strip() else None
    prov_filter_clean = provider_filter.strip().lower() if isinstance(provider_filter, str) and provider_filter.strip() else None
    if prov_filter_clean == 'all':
        prov_filter_clean = None
    discovered_providers = _discover_installed_hermes_providers(hermes_home)

    def _apply_alias_and_filter(raw_model: str) -> str | None:
        mapped = aliases.get(raw_model) or aliases.get(normalize_model_name(raw_model)) or raw_model
        if filter_mode == 'include' and filter_set:
            if mapped.lower() not in filter_set and raw_model.lower() not in filter_set:
                return None
        elif filter_mode == 'exclude' and filter_set:
            if mapped.lower() in filter_set or raw_model.lower() in filter_set:
                return None
        return mapped

    # Accumulators
    bucket_acc: dict[str, dict[str, Any]] = {
        bk: {
            **_empty_stats(),
            'cost_usd': 0.0,
            'by_source': defaultdict(lambda: {'cost_usd': 0.0, 'total_tokens': 0}),
            'by_model': defaultdict(lambda: {'cost_usd': 0.0, 'total_tokens': 0}),
        }
        for bk in bucket_keys
    }
    model_acc: dict[str, dict[str, Any]] = defaultdict(lambda: {**_empty_stats(), 'cost_usd': 0.0, 'sources': set(), 'providers': set(), 'pricing_source': 'default'})
    source_acc: dict[str, dict[str, Any]] = {
        sid: {**_empty_stats(), 'cost_usd': 0.0, 'last_hour_utc': None, 'archived_files': 0}
        for sid in SOURCE_META
    }
    provider_acc: dict[str, dict[str, Any]] = defaultdict(
        lambda: {**_empty_stats(), 'cost_usd': 0.0, 'last_hour_utc': None, 'models': set()}
    )
    totals = {**_empty_stats(), 'cost_usd': 0.0}
    unpriced_models: set[str] = set()

    allow_other_profiles = cfg.get('include_other_profiles') is True
    allowed_hermes_dbs = {str(p.resolve()) for p in _allowed_profile_dbs(hermes_home, cfg)}
    raw_cf = cache.get('files') if isinstance(cache, dict) else None
    cache_files: dict[str, Any] = raw_cf if isinstance(raw_cf, dict) else {}
    if account_filter is not None:
        cache_files = {'hermes::' + db: _observations(hermes_home, prov_filter_clean, account_filter, _cutoff(ts, cfg))
                       for db in allowed_hermes_dbs if cfg['enabled_sources'].get('hermes', True)}
    for fkey, entry in cache_files.items():
        if not isinstance(entry, dict):
            continue
        src_id = str(entry.get('source') or '')
        if src_id not in SOURCE_META:
            continue
        if src_id == 'hermes' and str(fkey).removeprefix('hermes::') not in allowed_hermes_dbs:
            continue
        if not cfg['enabled_sources'].get(src_id, True):
            continue
        if src_filter_clean not in (None, 'all', src_id):
            continue
        by_prov_hourly = entry.get('by_provider_hourly') if src_id == 'hermes' else None
        if isinstance(by_prov_hourly, dict):
            for hk_utc, prov_map in by_prov_hourly.items():
                if hk_utc < since_utc_hour or hk_utc > until_utc_hour:
                    continue
                if resolution == 'hourly':
                    bk_p = hk_utc
                else:
                    try:
                        dt_utc_p = datetime.strptime(hk_utc, '%Y-%m-%dT%H').replace(tzinfo=timezone.utc)
                        bk_p = dt_utc_p.astimezone(tz_obj).date().isoformat()
                    except ValueError:
                        continue
                if bk_p not in bucket_set or not isinstance(prov_map, dict):
                    continue
                for p_slug, p_models in prov_map.items():
                    if not isinstance(p_models, dict):
                        continue
                    clean_p = str(p_slug or '').strip().lower() or 'unattributed'
                    for raw_model, st in p_models.items():
                        if not isinstance(st, dict):
                            continue
                        model_name = _apply_alias_and_filter(str(raw_model))
                        if model_name is None:
                            continue
                        inp = int(st.get('input_tokens', 0) or 0)
                        cr = int(st.get('cached_input_tokens', 0) or 0)
                        cw = int(st.get('cache_creation_tokens', 0) or 0)
                        out = int(st.get('output_tokens', 0) or 0)
                        reas = int(st.get('reasoning_tokens', 0) or 0)
                        rec_cost = float(st.get('recorded_cost_usd', 0.0) or 0.0)
                        turns = int(st.get('turns', 0) or 0)
                        if inp + cr + cw + out == 0:
                            continue
                        cost_usd, pricing_src = compute_cost_usd(
                            model_name,
                            input_tokens=inp,
                            cached_input_tokens=cr,
                            cache_creation_tokens=cw,
                            output_tokens=out,
                            custom_pricing=custom_pricing,
                            recorded_cost_usd=rec_cost,
                        )
                        p_delta = {
                            'input_tokens': inp,
                            'cached_input_tokens': cr,
                            'cache_creation_tokens': cw,
                            'output_tokens': out,
                            'reasoning_tokens': reas,
                            'recorded_cost_usd': rec_cost,
                            'turns': turns,
                        }
                        pa = provider_acc[clean_p]
                        _add_stats(pa, p_delta)
                        pa['cost_usd'] += cost_usd
                        pa['models'].add(model_name)
                        if pa['last_hour_utc'] is None or hk_utc > pa['last_hour_utc']:
                            pa['last_hour_utc'] = hk_utc
                        if not prov_filter_clean or clean_p == prov_filter_clean:
                            model_acc[model_name]['providers'].add(clean_p)
        if src_filter_clean and src_filter_clean != 'all' and src_id != src_filter_clean:
            continue
        if prov_filter_clean and src_id != 'hermes':
            continue
        if entry.get('archived'):
            source_acc[src_id]['archived_files'] += 1
        if prov_filter_clean:
            if not isinstance(by_prov_hourly, dict):
                continue
            hourly_iter = [
                (hk_u, (pmap.get(prov_filter_clean) or {}))
                for hk_u, pmap in by_prov_hourly.items()
                if isinstance(pmap, dict) and prov_filter_clean in pmap
            ]
        else:
            hourly = entry.get('hourly')
            if not isinstance(hourly, dict):
                continue
            hourly_iter = list(hourly.items())
        for hk_utc, models_map in hourly_iter:
            if hk_utc < prev_since or hk_utc > until_utc_hour:
                continue
            if resolution == 'hourly':
                bk = hk_utc
            else:
                try:
                    dt_utc = datetime.strptime(hk_utc, '%Y-%m-%dT%H').replace(tzinfo=timezone.utc)
                    bk = dt_utc.astimezone(tz_obj).date().isoformat()
                except ValueError:
                    continue
            is_previous = prev_first <= bk <= prev_last
            if not is_previous and bk not in bucket_set:
                continue
            if not isinstance(models_map, dict):
                continue
            for raw_model, st in models_map.items():
                if not isinstance(st, dict):
                    continue
                model_name = _apply_alias_and_filter(str(raw_model))
                if model_name is None:
                    continue
                inp = int(st.get('input_tokens', 0) or 0)
                cr = int(st.get('cached_input_tokens', 0) or 0)
                cw = int(st.get('cache_creation_tokens', 0) or 0)
                out = int(st.get('output_tokens', 0) or 0)
                reas = int(st.get('reasoning_tokens', 0) or 0)
                rec_cost = float(st.get('recorded_cost_usd', 0.0) or 0.0)
                turns = int(st.get('turns', 0) or 0)
                tok_total = inp + cr + cw + out
                if tok_total == 0:
                    continue
                cost_usd, pricing_src = compute_cost_usd(
                    model_name,
                    input_tokens=inp,
                    cached_input_tokens=cr,
                    cache_creation_tokens=cw,
                    output_tokens=out,
                    custom_pricing=custom_pricing,
                    recorded_cost_usd=rec_cost,
                )
                if is_previous:
                    previous['total_tokens'] += tok_total
                    previous['cost_usd'] += cost_usd
                    continue
                if src_id == 'hermes':
                    name = active_profile_name(Path(fkey.removeprefix('hermes::')).parent)
                    profile_totals[name]['total_tokens'] += tok_total
                    profile_totals[name]['cost_usd'] += cost_usd
                if pricing_src == 'unpriced':
                    unpriced_models.add(model_name)
                delta = {
                    'input_tokens': inp,
                    'cached_input_tokens': cr,
                    'cache_creation_tokens': cw,
                    'output_tokens': out,
                    'reasoning_tokens': reas,
                    'recorded_cost_usd': rec_cost,
                    'turns': turns,
                }
                # Bucket
                b = bucket_acc[bk]
                _add_stats(b, delta)
                b['cost_usd'] += cost_usd
                b['by_source'][src_id]['cost_usd'] += cost_usd
                b['by_source'][src_id]['total_tokens'] += tok_total
                b['by_model'][model_name]['cost_usd'] += cost_usd
                b['by_model'][model_name]['total_tokens'] += tok_total
                # Model
                m = model_acc[model_name]
                _add_stats(m, delta)
                m['cost_usd'] += cost_usd
                m['sources'].add(src_id)
                m['pricing_source'] = pricing_src
                # Source
                s = source_acc[src_id]
                _add_stats(s, delta)
                s['cost_usd'] += cost_usd
                if s['last_hour_utc'] is None or hk_utc > s['last_hour_utc']:
                    s['last_hour_utc'] = hk_utc
                # Totals
                _add_stats(totals, delta)
                totals['cost_usd'] += cost_usd

    def _calc_cache_hit(inp: int, cr: int) -> float | None:
        denom = inp + cr
        if denom <= 0:
            return None
        return round((cr / denom) * 100.0, 2)

    total_tokens = totals['input_tokens'] + totals['cached_input_tokens'] + totals['cache_creation_tokens'] + totals['output_tokens']
    totals_out = {
        'cost_usd': round(totals['cost_usd'], 4),
        'total_tokens': total_tokens,
        'input_tokens': totals['input_tokens'],
        'cached_input_tokens': totals['cached_input_tokens'],
        'cache_creation_tokens': totals['cache_creation_tokens'],
        'output_tokens': totals['output_tokens'],
        'reasoning_tokens': totals['reasoning_tokens'],
        'cache_hit_rate': _calc_cache_hit(totals['input_tokens'], totals['cached_input_tokens']),
        'turns': totals['turns'],
        'usage_status': 'complete' if (total_tokens > 0 and not unpriced_models) else ('partial' if total_tokens > 0 else 'unavailable'),
    }

    buckets_out: list[dict[str, Any]] = []
    for bk in bucket_keys:
        b = bucket_acc[bk]
        btok = b['input_tokens'] + b['cached_input_tokens'] + b['cache_creation_tokens'] + b['output_tokens']
        buckets_out.append({
            'key': bk,
            'label': bucket_labels[bk],
            'cost_usd': round(b['cost_usd'], 4),
            'total_tokens': btok,
            'input_tokens': b['input_tokens'],
            'cached_input_tokens': b['cached_input_tokens'],
            'cache_creation_tokens': b['cache_creation_tokens'],
            'output_tokens': b['output_tokens'],
            'reasoning_tokens': b['reasoning_tokens'],
            'turns': b['turns'],
            'by_source': {k: {'cost_usd': round(v['cost_usd'], 4), 'total_tokens': v['total_tokens']} for k, v in b['by_source'].items()},
            'by_model': {k: {'cost_usd': round(v['cost_usd'], 4), 'total_tokens': v['total_tokens']} for k, v in b['by_model'].items()},
        })

    by_model_out: list[dict[str, Any]] = []
    for model_name, m in model_acc.items():
        mtok = m['input_tokens'] + m['cached_input_tokens'] + m['cache_creation_tokens'] + m['output_tokens']
        if mtok == 0 and m['turns'] == 0:
            continue
        rates, _ = lookup_model_pricing(model_name, custom_pricing)
        by_model_out.append({
            'model': model_name,
            'sources': sorted(m['sources']),
            'providers': sorted(m['providers']),
            'cost_usd': round(m['cost_usd'], 4),
            'total_tokens': mtok,
            'input_tokens': m['input_tokens'],
            'cached_input_tokens': m['cached_input_tokens'],
            'cache_creation_tokens': m['cache_creation_tokens'],
            'output_tokens': m['output_tokens'],
            'reasoning_tokens': m['reasoning_tokens'],
            'cache_hit_rate': _calc_cache_hit(m['input_tokens'], m['cached_input_tokens']),
            'turns': m['turns'],
            'pricing_source': m['pricing_source'],
            'rates_per_m': {
                'input_per_m': rates[0],
                'cached_input_per_m': rates[1],
                'cache_write_per_m': rates[2],
                'output_per_m': rates[3],
            } if rates is not None else None,
        })
    by_model_out.sort(key=lambda r: (-r['cost_usd'], -r['total_tokens'], r['model']))

    by_provider_out: list[dict[str, Any]] = []
    all_provider_slugs = set(provider_acc.keys()) | set(discovered_providers.keys())
    for slug in sorted(all_provider_slugs):
        pa = provider_acc.get(slug)
        dmeta = discovered_providers.get(slug) or {}
        if pa is not None:
            ptok = pa['input_tokens'] + pa['cached_input_tokens'] + pa['cache_creation_tokens'] + pa['output_tokens']
            by_provider_out.append({
                'id': slug,
                'label': _provider_display_label(slug, discovered_providers),
                'installed': bool(dmeta.get('installed')),
                'plugin_source': dmeta.get('plugin_source'),
                'has_usage_hook': bool(dmeta.get('has_usage_hook')),
                'cost_usd': round(pa['cost_usd'], 4),
                'total_tokens': ptok,
                'input_tokens': pa['input_tokens'],
                'cached_input_tokens': pa['cached_input_tokens'],
                'cache_creation_tokens': pa['cache_creation_tokens'],
                'output_tokens': pa['output_tokens'],
                'reasoning_tokens': pa['reasoning_tokens'],
                'cache_hit_rate': _calc_cache_hit(pa['input_tokens'], pa['cached_input_tokens']),
                'turns': pa['turns'],
                'models_count': len(pa['models']),
                'last_activity_utc': (pa['last_hour_utc'] + ':00:00Z') if pa['last_hour_utc'] else None,
            })
        elif dmeta.get('installed'):
            by_provider_out.append({
                'id': slug,
                'label': _provider_display_label(slug, discovered_providers),
                'installed': True,
                'plugin_source': dmeta.get('plugin_source'),
                'has_usage_hook': bool(dmeta.get('has_usage_hook')),
                'cost_usd': 0.0,
                'total_tokens': 0,
                'input_tokens': 0,
                'cached_input_tokens': 0,
                'cache_creation_tokens': 0,
                'output_tokens': 0,
                'reasoning_tokens': 0,
                'cache_hit_rate': None,
                'turns': 0,
                'models_count': 0,
                'last_activity_utc': None,
            })
    by_provider_out.sort(key=lambda r: (-r['cost_usd'], -r['total_tokens'], not r['installed'], r['id']))

    by_source_out: list[dict[str, Any]] = []
    for sid, meta in SOURCE_META.items():
        loc = locations[sid]
        s = source_acc[sid]
        stok = s['input_tokens'] + s['cached_input_tokens'] + s['cache_creation_tokens'] + s['output_tokens']
        entry_out = {
            'id': sid,
            'label': meta['label'],
            'kind': meta['kind'],
            'installed': bool(loc['installed']),
            'enabled': bool(cfg['enabled_sources'].get(sid, True)),
            'paths_count': len(loc['paths']),
            'files_scanned': files_scanned.get(sid, 0),
            'archived_files': s['archived_files'],
            'cost_usd': round(s['cost_usd'], 4),
            'total_tokens': stok,
            'input_tokens': s['input_tokens'],
            'cached_input_tokens': s['cached_input_tokens'],
            'cache_creation_tokens': s['cache_creation_tokens'],
            'output_tokens': s['output_tokens'],
            'reasoning_tokens': s['reasoning_tokens'],
            'cache_hit_rate': _calc_cache_hit(s['input_tokens'], s['cached_input_tokens']),
            'turns': s['turns'],
            'last_activity_utc': (s['last_hour_utc'] + ':00:00Z') if s['last_hour_utc'] else None,
        }
        if sid == 'hermes':
            entry_out['profile_scope'] = profile_scope(cfg)
        by_source_out.append(entry_out)

    retention_clipped = False
    if resolution == 'daily' and cfg['retention_days'] != 'unlimited':
        try:
            ret_days = int(cfg['retention_days'])
            cutoff_day = (datetime.fromtimestamp(ts, tz=timezone.utc) - timedelta(days=ret_days)).astimezone(tz_obj).date()
            retention_clipped = start_day < cutoff_day
        except (TypeError, ValueError):
            retention_clipped = False

    current_cfg = read_analytics_config(hermes_home)
    if cfg != current_cfg or allowed_hermes_dbs != {str(p.resolve()) for p in _allowed_profile_dbs(hermes_home, current_cfg)}:
        raise ValueError('Analytics scope changed. Refresh the report.')
    if cfg['retention_days'] != 'unlimited':
        earliest = ts - int(cfg['retention_days']) * 86400
        previous['retention_clipped'] = (prev_first < _hour_key_utc(earliest) if resolution == 'hourly' else
                                         prev_start <= datetime.fromtimestamp(earliest, tz_obj).date())
    previous['cost_usd'] = round(previous['cost_usd'], 6)
    budget = cfg['budget_usd']
    cost = totals['cost_usd']
    alert = 'off' if not budget else 'exceeded' if cost >= budget else 'warning' if cost >= budget * 0.8 else 'ok'
    forecast = None
    if total_tokens and not unpriced_models and not retention_clipped and end_day <= now_local.date():
        forecast = round(cost * 30 / (1 if resolution == 'hourly' else num_days), 4)
    insights = {'previous': previous if previous['total_tokens'] else None, 'forecast_30d_usd': forecast,
                'budget_usd': budget, 'budget_alert': alert,
                'by_profile': [dict(profile=k, **v) for k, v in sorted(profile_totals.items())]}
    scan_ms = int((time.monotonic() - t0) * 1000)
    return {
        'contract_version': ANALYTICS_CONTRACT_VERSION,
        'window': win,
        'start_date': start_day.isoformat(),
        'end_date': end_day.isoformat(),
        'days_in_range': len(bucket_keys) if resolution == 'daily' else 1,
        'resolution': resolution,
        'time_zone': tz_label,
        'read_at': _rt.now_iso(),
        'scan_duration_ms': scan_ms,
        'retention_days': cfg['retention_days'],
        'retention_clipped': retention_clipped,
        'insights': insights,
        'account_attribution': ('observed' if total_tokens else 'unavailable') if account_filter else 'aggregate',
        'provider_filter': prov_filter_clean,
        'totals': totals_out,
        'buckets': buckets_out,
        'by_model': by_model_out,
        'by_source': by_source_out,
        'by_provider': by_provider_out,
        'unpriced_models': sorted(unpriced_models),
        'config': public_analytics_config(hermes_home, cfg),
    }