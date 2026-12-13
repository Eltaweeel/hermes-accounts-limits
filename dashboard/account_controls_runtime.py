"""Shared v4 runtime for Hermes Accounts & Limits.

Owns:
- Principal-based Codex deduplication (supports 2+ accounts; ignores duplicate-principal
  rows like device_code without deleting them from auth.json).
- Clock-priming + 70/30 weighted pool routing (starts both 5-hour windows together on the
  first two selections, then routes 70% primary / 30% secondary, with 100% auto-failover).
- Per-chat account bindings & live failover status in account-controls/session-bindings.json.
- Unified multi-provider account discovery across openai-codex, antigravity,
  claude-subscription-directsdk-experimental, and any other pooled provider in auth.json.

Pure Python stdlib (no secret material ever returned or logged).
"""

from __future__ import annotations

import base64
from contextlib import contextmanager
import json
import math
import os
import re
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

try:
    import fcntl
except ImportError:  # Windows / non-POSIX
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:  # POSIX
    msvcrt = None  # type: ignore[assignment]

PLUGIN_VERSION: str = '5.0.0'
_LOCAL_LOCKS_GUARD = threading.Lock()
_LOCAL_LOCKS: dict[str, threading.RLock] = {}
_RUNTIME_HOOKS_TOUCH_AT: float = 0.0
_RUNTIME_HOOKS_THROTTLE_SECONDS: float = 600.0
_RUNTIME_HOOKS_STALE_SECONDS: float = 3600.0 * 24.0
_LAST_SESSION_RUNTIME_CACHE: dict[tuple[str, str, str], tuple[str | None, str | None, bool, str | None]] = {}


# Optional user-supplied label -> slot overrides (never hardcoded to personal accounts).
# Can also be configured via HERMES_ACCOUNT_SLOT_MAP='{"MyWorkAccount":"A"}'.
CODEX_KNOWN_LABELS: dict[str, str] = {}
GENERIC_CODEX_LABELS: frozenset[str] = frozenset({'', 'device_code', 'unlabelled', 'default', 'codex'})
AGY_KNOWN_SLOTS: tuple[str, ...] = ('A', 'B')
DEFAULT_WEIGHTED_RATIO: tuple[int, int] = (70, 30)
WEIGHTED_RATIO: tuple[int, int] = DEFAULT_WEIGHTED_RATIO
POOL_RATIO_PRESETS: tuple[tuple[int, int], ...] = ((50, 50), (60, 40), (70, 30), (80, 20), (90, 10))
POOL_RATIO_MIN_PCT: int = 5
POOL_RATIO_MAX_PCT: int = 95
# 7 primary (0) + 3 secondary (1) per 10-step cycle; smoothly interleaved.
WEIGHTED_SCHEDULE_70_30: tuple[int, ...] = (0, 0, 1, 0, 0, 1, 0, 0, 1, 0)
CLOCK_PRIME_WINDOW_SECONDS: float = 5.0 * 3600.0
CLAUDE_COOLDOWN_DEFAULT_SECONDS: float = 1800.0


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_hermes_home() -> Path:
    """Resolve active Hermes profile home (public contract with sibling plugins).

    Checks Hermes context-local get_hermes_home() first so multi-profile turns read
    their own profile's bindings and mode, then HERMES_HOME env, then ~/.hermes.
    """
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


def root_hermes_home() -> Path:
    """Resolve root Hermes home for process-wide metadata (e.g. runtime-hooks.json)."""
    try:
        from hermes_constants import get_default_hermes_root
        root = get_default_hermes_root()
        if root:
            return Path(root)
    except Exception:
        pass
    return default_hermes_home()


def controls_dir(home: Path | str | None = None) -> Path:
    base = Path(home) if home is not None else default_hermes_home()
    return base / 'account-controls'


def runtime_hooks_path(home: Path | str | None = None) -> Path:
    base = Path(home) if home is not None else root_hermes_home()
    return base / 'account-controls' / 'runtime-hooks.json'


def bindings_path(home: Path | str | None = None) -> Path:
    return controls_dir(home) / 'session-bindings.json'


def pool_state_path(home: Path | str | None = None) -> Path:
    return controls_dir(home) / 'pool-state.json'


def pool_config_path(home: Path | str | None = None) -> Path:
    return controls_dir(home) / 'pool-config.json'


def codex_mode_path(home: Path | str | None = None) -> Path:
    return controls_dir(home) / 'codex-mode.json'


def agy_controls_dir(home: Path | str | None = None) -> Path:
    mode_env = os.environ.get('HERMES_AGY_MODE_FILE', '').strip()
    if mode_env:
        return Path(mode_env).parent
    return controls_dir(home) / 'antigravity'


def claude_accounts_root(home: Path | str | None = None) -> Path:
    env = os.environ.get('HERMES_CLAUDE_ACCOUNTS_ROOT', '').strip()
    if env:
        return Path(env)
    return controls_dir(home) / 'claude' / 'accounts'


def claude_state_path(home: Path | str | None = None) -> Path:
    return controls_dir(home) / 'claude' / 'state.json'


# ---------------------------------------------------------------------------
# Atomic portable locked JSON helpers (POSIX fcntl + Windows msvcrt fallback)
# ---------------------------------------------------------------------------

def _read_json_unlocked(path: Path, default: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else (dict(default) if default is not None else {})
    except (OSError, ValueError):
        return dict(default) if default is not None else {}


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, indent=2, sort_keys=True)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _get_thread_lock(lock_key: str) -> threading.RLock:
    with _LOCAL_LOCKS_GUARD:
        lock = _LOCAL_LOCKS.get(lock_key)
        if lock is None:
            lock = threading.RLock()
            _LOCAL_LOCKS[lock_key] = lock
        return lock


def _with_file_lock(path: Path, *, timeout: float | None = None, blocking: bool = True):
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path if path.name.endswith('.lock') else path.with_name(path.name + '.lock')
    tlock = _get_thread_lock(str(lock_path))
    if not blocking:
        acquired_t = tlock.acquire(blocking=False)
        if not acquired_t:
            raise BlockingIOError(f'Lock busy for {lock_path.name}')
    else:
        acquired_t = tlock.acquire(timeout=timeout) if timeout is not None else tlock.acquire()
        if not acquired_t:
            raise TimeoutError(f'Timed out acquiring local lock for {lock_path.name}')
    fd = -1
    try:
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        deadline = (time.monotonic() + float(timeout)) if (blocking and timeout is not None) else None
        if fcntl is not None:
            while True:
                try:
                    nonblock = (not blocking) or (deadline is not None)
                    flags = fcntl.LOCK_EX | (fcntl.LOCK_NB if nonblock else 0)
                    fcntl.flock(fd, flags)
                    break
                except BlockingIOError:
                    if not blocking:
                        raise
                    if deadline is not None and time.monotonic() >= deadline:
                        raise TimeoutError(f'Timed out acquiring file lock for {lock_path.name}') from None
                    time.sleep(0.02)
        elif msvcrt is not None:
            if os.fstat(fd).st_size == 0:
                os.write(fd, b'0')
            os.lseek(fd, 0, os.SEEK_SET)
            lk_nblck = getattr(msvcrt, 'LK_NBLCK', 2)
            lk_lock = getattr(msvcrt, 'LK_LOCK', 1)
            locking_fn = getattr(msvcrt, 'locking', None)
            if locking_fn is not None:
                while True:
                    try:
                        nonblock = (not blocking) or (deadline is not None)
                        mode = lk_nblck if nonblock else lk_lock
                        locking_fn(fd, mode, 1)
                        break
                    except OSError:
                        if not blocking:
                            raise BlockingIOError(f'Lock busy for {lock_path.name}') from None
                        if deadline is not None and time.monotonic() >= deadline:
                            raise TimeoutError(f'Timed out acquiring file lock for {lock_path.name}') from None
                        time.sleep(0.02)
        return (fd, tlock)
    except Exception:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        tlock.release()
        raise


def _release_file_lock(handle) -> None:
    if isinstance(handle, tuple):
        fd, tlock = handle
    else:
        fd, tlock = handle, None
    try:
        if fcntl is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        elif msvcrt is not None:
            try:
                locking_fn = getattr(msvcrt, 'locking', None)
                if locking_fn is not None:
                    os.lseek(fd, 0, os.SEEK_SET)
                    locking_fn(fd, getattr(msvcrt, 'LK_UNLCK', 0), 1)
            except OSError:
                pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
        if tlock is not None:
            tlock.release()


@contextmanager
def portable_file_lock(path: Path, *, timeout: float | None = None, blocking: bool = True):
    handle = _with_file_lock(path, timeout=timeout, blocking=blocking)
    try:
        yield
    finally:
        _release_file_lock(handle)


def write_runtime_hooks_status(
    *,
    installed: bool,
    seam: str,
    version: str = PLUGIN_VERSION,
    core_version: str | None = None,
    reason: str | None = None,
    home: Path | str | None = None,
) -> None:
    global _RUNTIME_HOOKS_TOUCH_AT
    path = runtime_hooks_path(home)
    payload = {
        'installed': bool(installed),
        'seam': seam,
        'version': version,
        'core_version': core_version,
        'reason': reason,
        'updated_at': now_iso(),
    }
    try:
        with portable_file_lock(path, timeout=1.0):
            _write_json_atomic(path, payload)
        _RUNTIME_HOOKS_TOUCH_AT = time.monotonic()
    except Exception:
        pass


def touch_runtime_hooks_heartbeat(
    *,
    seam: str,
    version: str = PLUGIN_VERSION,
    core_version: str | None = None,
    home: Path | str | None = None,
) -> None:
    global _RUNTIME_HOOKS_TOUCH_AT
    now_mono = time.monotonic()
    if _RUNTIME_HOOKS_TOUCH_AT and (now_mono - _RUNTIME_HOOKS_TOUCH_AT) < _RUNTIME_HOOKS_THROTTLE_SECONDS:
        return
    write_runtime_hooks_status(installed=True, seam=seam, version=version, core_version=core_version, home=home)


def read_runtime_hooks_status(home: Path | str | None = None, *, expected_version: str = PLUGIN_VERSION) -> dict[str, Any]:
    path = runtime_hooks_path(home)
    data = _read_json_unlocked(path, {})
    if not data:
        return {'state': 'unknown', 'seam': None, 'version': None, 'version_mismatch': False}
    installed = bool(data.get('installed'))
    seam = data.get('seam') if isinstance(data.get('seam'), str) else None
    version = data.get('version') if isinstance(data.get('version'), str) else None
    updated_at = data.get('updated_at') if isinstance(data.get('updated_at'), str) else None
    reason = data.get('reason') if isinstance(data.get('reason'), str) else None
    version_mismatch = bool(installed and version and version != expected_version)
    if not installed:
        return {
            'state': 'unavailable',
            'seam': seam,
            'version': version,
            'updated_at': updated_at,
            'reason': reason,
            'version_mismatch': False,
        }
    state = 'active'
    if updated_at:
        try:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(updated_at.replace('Z', '+00:00'))).total_seconds()
            if age > _RUNTIME_HOOKS_STALE_SECONDS:
                state = 'stale'
        except ValueError:
            state = 'stale'
    else:
        state = 'stale'
    return {
        'state': state,
        'seam': seam,
        'version': version,
        'core_version': data.get('core_version'),
        'updated_at': updated_at,
        'version_mismatch': version_mismatch,
    }


# ---------------------------------------------------------------------------
# Codex principal deduplication (pure stdlib JWT decoder, zero secret leaks)
# ---------------------------------------------------------------------------

def codex_principal(row: dict[str, Any] | Any) -> tuple[str, str] | None:
    """Return (chatgpt_account_id, sub) from a Codex JWT access_token, or None."""
    token = row.get('access_token') if isinstance(row, dict) else getattr(row, 'access_token', None)
    if not isinstance(token, str) or not token:
        return None
    parts = token.split('.')
    if len(parts) < 2:
        return None
    try:
        payload_b64 = parts[1] + '=' * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload_b64.encode('ascii')).decode('utf-8'))
    except Exception:
        return None
    if not isinstance(claims, dict):
        return None
    auth_claim = claims.get('https://api.openai.com/auth')
    acct = auth_claim.get('chatgpt_account_id') if isinstance(auth_claim, dict) else None
    sub = claims.get('sub')
    if isinstance(acct, str) and acct.strip() and isinstance(sub, str) and sub.strip():
        return (acct.strip(), sub.strip())
    return None


def _next_slot_letter(used: set[str]) -> str:
    for code in range(ord('A'), ord('Z') + 1):
        letter = chr(code)
        if letter not in used:
            used.add(letter)
            return letter
    idx = 1
    while f'S{idx}' in used:
        idx += 1
    key = f'S{idx}'
    used.add(key)
    return key


# ---------------------------------------------------------------------------
# Codex CLI slot anchors: tie each slot letter to one real account everywhere
# ---------------------------------------------------------------------------

_CLI_PRINCIPAL_CACHE: dict[str, tuple[int, tuple[str, str] | None]] = {}


def codex_cli_slot_homes(home: Path | str | None = None) -> dict[str, Path]:
    """Return {slot_letter: CODEX_HOME} for the native Codex CLI slots.

    Matches the delegation resolver layout: slot A is ``~/.codex`` (or
    ``HERMES_CODEX_CLI_A_HOME``); every other slot lives under
    ``<hermes_home>/account-controls/codex-cli/<LETTER>`` (``B`` may be
    overridden with ``HERMES_CODEX_CLI_B_HOME``).
    """
    homes: dict[str, Path] = {}
    base = controls_dir(home) / 'codex-cli'
    try:
        children = sorted(base.iterdir()) if base.is_dir() else []
    except OSError:
        children = []
    for child in children:
        name = child.name
        if len(name) == 1 and 'A' <= name <= 'Z' and child.is_dir():
            homes[name] = child
    homes['A'] = Path(os.environ.get('HERMES_CODEX_CLI_A_HOME') or str(Path.home() / '.codex'))
    homes['B'] = Path(os.environ.get('HERMES_CODEX_CLI_B_HOME') or str(base / 'B'))
    return homes


def codex_cli_slot_principals(
    home: Path | str | None = None,
    homes: dict[str, Path | str] | None = None,
) -> dict[str, tuple[str, str]]:
    """Map Codex CLI slot letter -> JWT principal (account id, sub).

    Only the non-secret principal claims are decoded; tokens are never stored,
    logged or returned. Results are cached per auth.json mtime. Slots that share
    a principal are dropped as ambiguous. Disable with
    ``HERMES_ACCOUNT_CLI_ANCHORS=0``.
    """
    if os.environ.get('HERMES_ACCOUNT_CLI_ANCHORS', '').strip().lower() in ('0', 'false', 'off', 'no'):
        return {}
    slot_homes = homes if homes is not None else codex_cli_slot_homes(home)
    found: dict[str, tuple[str, str]] = {}
    for letter, slot_home in slot_homes.items():
        auth_path = Path(slot_home) / 'auth.json'
        try:
            mtime = auth_path.stat().st_mtime_ns
        except OSError:
            continue
        cache_key = str(auth_path)
        cached = _CLI_PRINCIPAL_CACHE.get(cache_key)
        if cached is not None and cached[0] == mtime:
            principal = cached[1]
        else:
            principal = None
            try:
                data = json.loads(auth_path.read_text(encoding='utf-8'))
                tokens = data.get('tokens') if isinstance(data, dict) else None
                token = tokens.get('access_token') if isinstance(tokens, dict) else None
                if isinstance(token, str) and token:
                    principal = codex_principal({'access_token': token})
            except Exception:
                principal = None
            _CLI_PRINCIPAL_CACHE[cache_key] = (mtime, principal)
        if principal is not None:
            found[str(letter).upper()] = principal
    counts: dict[tuple[str, str], int] = {}
    for principal in found.values():
        counts[principal] = counts.get(principal, 0) + 1
    return {k: p for k, p in found.items() if counts[p] == 1}


def dedupe_codex_rows(
    rows: list[dict[str, Any]],
    slot_anchors: dict[str, tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Group openai-codex pool rows by JWT principal without modifying auth.json.

    Returns:
      canonical: list of dicts {key, row, duplicate_ids, principal}
      ignored_duplicates: list of dicts {id, label, duplicate_of, canonical_id}
      id_to_key: map of EVERY row id (canonical + duplicate) -> canonical slot key
      principal_to_key: map of principal tuple -> canonical slot key
      invalid_rows: rows missing access_token or id
    """
    valid_rows: list[dict[str, Any]] = []
    invalid_rows: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        rid = row.get('id')
        tok = str(row.get('access_token') or '').strip()
        if not isinstance(rid, str) or not rid or not tok:
            invalid_rows.append(row)
            continue
        valid_rows.append(row)

    # Group rows sharing the same verified JWT principal.
    # Rows with non-JWT tokens (e.g. unit-test fixtures) stay ungrouped unless
    # they are an unlabelled exact-token duplicate.
    groups: list[list[dict[str, Any]]] = []
    principal_groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in valid_rows:
        principal = codex_principal(row)
        if principal is not None:
            bucket = principal_groups.get(principal)
            if bucket is None:
                bucket = []
                principal_groups[principal] = bucket
                groups.append(bucket)
            bucket.append(row)
        else:
            groups.append([row])

    effective_known: dict[str, str] = dict(CODEX_KNOWN_LABELS)
    env_map_raw = os.environ.get('HERMES_ACCOUNT_SLOT_MAP', '').strip()
    if env_map_raw:
        try:
            parsed_map = json.loads(env_map_raw)
            if isinstance(parsed_map, dict):
                for k, v in parsed_map.items():
                    if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip():
                        effective_known[k.strip()] = v.strip().upper()
        except Exception:
            pass

    used_keys: set[str] = set()
    # Reserve any explicitly mapped label keys first so custom slots stay deterministic.
    for bucket in groups:
        for row in bucket:
            known = effective_known.get(str(row.get('label') or ''))
            if known:
                used_keys.add(known)

    canonical: list[dict[str, Any]] = []
    ignored_duplicates: list[dict[str, Any]] = []
    id_to_key: dict[str, str] = {}
    principal_to_key: dict[tuple[str, str], str] = {}
    duplicate_known_collision = False

    # Pick the best canonical row per deduplicated principal bucket first,
    # then assign slot letters in a stable, priority-independent order so
    # swapping priorities (A first <-> B first) never swaps slot letters.
    bucket_winners: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for bucket in groups:
        known_in_bucket = [r for r in bucket if str(r.get('label') or '') in effective_known]
        known_keys_in_bucket = {effective_known[str(r.get('label') or '')] for r in known_in_bucket}
        if len(known_keys_in_bucket) > 1:
            duplicate_known_collision = True

        def _rank(r: dict[str, Any]) -> tuple[int, int, int, int, int, str]:
            lbl = str(r.get('label') or '').strip()
            is_known = 0 if lbl in effective_known else 1
            is_generic = 1 if lbl.lower() in GENERIC_CODEX_LABELS else 0
            disabled = 1 if r.get('disabled') else 0
            dead = 1 if r.get('last_status') == 'dead' else 0
            prio = int(r.get('priority', 0) or 0)
            return (is_known, is_generic, disabled, dead, prio, str(r.get('id') or ''))

        ordered_bucket = sorted(bucket, key=_rank)
        bucket_winners.append((ordered_bucket[0], ordered_bucket))

    # Anchor letters to the native Codex CLI slots (delegation relay/resolver) so
    # "Slot B" names the same real account in the dashboard, chat pins and
    # delegated jobs. Explicit label maps win; anchors claim only free letters.
    if slot_anchors is None:
        try:
            slot_anchors = codex_cli_slot_principals()
        except Exception:
            slot_anchors = {}
    anchor_by_principal: dict[tuple[str, str], str] = {}
    for anchor_key, anchor_principal in (slot_anchors or {}).items():
        if anchor_key not in used_keys and anchor_principal not in anchor_by_principal:
            anchor_by_principal[anchor_principal] = anchor_key
    anchored_present: dict[tuple[str, str], str] = {}
    for winner, _bucket in bucket_winners:
        if str(winner.get('label') or '').strip() in effective_known:
            continue
        principal = codex_principal(winner)
        if principal is not None and principal in anchor_by_principal:
            anchored_present[principal] = anchor_by_principal[principal]
            used_keys.add(anchor_by_principal[principal])

    # Sort remaining buckets deterministically by (added_at, id) so slot letters A/B/C...
    # stay stable across priority changes.
    def _slot_order(item: tuple[dict[str, Any], list[dict[str, Any]]]) -> tuple[int, str, str]:
        w = item[0]
        lbl = str(w.get('label') or '').strip()
        is_mapped = 0 if lbl in effective_known else 1
        added = str(w.get('added_at') or w.get('created_at') or '')
        return (is_mapped, added, str(w.get('id') or ''))

    for winner, ordered_bucket in sorted(bucket_winners, key=_slot_order):
        label = str(winner.get('label') or '').strip()
        winner_principal = codex_principal(winner)
        if label in effective_known:
            key = effective_known[label]
            slot_source = 'label_map'
        elif winner_principal is not None and winner_principal in anchored_present:
            key = anchored_present[winner_principal]
            slot_source = 'codex_cli'
        else:
            key = _next_slot_letter(used_keys)
            slot_source = 'stable_order'

        principal = winner_principal
        if principal is not None:
            principal_to_key[principal] = key

        dup_ids: list[str] = []
        id_to_key[str(winner.get('id'))] = key
        for extra in ordered_bucket[1:]:
            eid = str(extra.get('id') or '')
            if eid:
                dup_ids.append(eid)
                id_to_key[eid] = key
            ignored_duplicates.append({
                'id': eid,
                'label': str(extra.get('label') or 'Unlabelled'),
                'duplicate_of': key,
                'canonical_id': str(winner.get('id') or ''),
            })

        canonical.append({
            'key': key,
            'row': winner,
            'duplicate_ids': dup_ids,
            'principal': principal,
            'slot_source': slot_source,
        })

    canonical.sort(key=lambda item: (int(item['row'].get('priority', 0) or 0), item['key']))
    return {
        'canonical': canonical,
        'ignored_duplicates': ignored_duplicates,
        'id_to_key': id_to_key,
        'principal_to_key': principal_to_key,
        'invalid_rows': invalid_rows,
        'duplicate_known_collision': duplicate_known_collision,
    }


# ---------------------------------------------------------------------------
# Configurable weighted pool ratios & smooth schedule builder
# ---------------------------------------------------------------------------

def normalize_pool_ratio(value: Any) -> tuple[int, int]:
    """Validate and normalize a primary/secondary weighted pool ratio.

    Accepts [p, s], (p, s), {'primary': p, 'secondary': s}, '60/40', '50-50',
    or a single primary percentage int (e.g. 60 -> (60, 40)).
    Enforces integer percentages summing to 100 with primary in [5, 95].
    """
    p: int | None = None
    s: int | None = None
    if isinstance(value, bool):
        raise ValueError('Pool ratio must be a valid primary/secondary split (5-95%).')
    if isinstance(value, int):
        p = value
        s = 100 - value
    elif isinstance(value, str):
        raw = value.strip()
        m = re.fullmatch(r'(\d{1,3})\s*[/:-]\s*(\d{1,3})', raw)
        if m:
            p, s = int(m.group(1)), int(m.group(2))
        elif re.fullmatch(r'(\d{1,3})%?', raw):
            p = int(raw.rstrip('%'))
            s = 100 - p
        else:
            raise ValueError(f'Invalid pool ratio format: {value!r}')
    elif isinstance(value, (list, tuple)) and len(value) == 2:
        if isinstance(value[0], bool) or isinstance(value[1], bool):
            raise ValueError('Pool ratio entries must be integers.')
        try:
            p = int(value[0])
            s = int(value[1])
        except (TypeError, ValueError) as exc:
            raise ValueError('Pool ratio entries must be integers.') from exc
    elif isinstance(value, dict):
        raw_p = value.get('primary', value.get('primary_pct'))
        raw_s = value.get('secondary', value.get('secondary_pct'))
        if isinstance(raw_p, bool) or isinstance(raw_s, bool):
            raise ValueError('Pool ratio entries must be integers.')
        if raw_p is not None:
            try:
                p = int(raw_p)
                s = int(raw_s) if raw_s is not None else (100 - p)
            except (TypeError, ValueError) as exc:
                raise ValueError('Pool ratio entries must be integers.') from exc
    if p is None or s is None:
        raise ValueError('Pool ratio must specify a primary/secondary split summing to 100.')
    if p + s != 100:
        raise ValueError(f'Pool ratio must sum to 100 (got {p}/{s}).')
    if p < POOL_RATIO_MIN_PCT or p > POOL_RATIO_MAX_PCT:
        raise ValueError(f'Primary pool share must be between {POOL_RATIO_MIN_PCT}% and {POOL_RATIO_MAX_PCT}% (got {p}%).')
    return (p, s)


def build_weighted_schedule(primary_pct: int, secondary_pct: int | None = None) -> tuple[int, ...]:
    """Build a deterministic, smoothly interleaved schedule for any primary/secondary split.

    0 = primary account, 1 = secondary/other accounts.
    Preserves exact WEIGHTED_SCHEDULE_70_30 for (70, 30).
    """
    p_pct, s_pct = normalize_pool_ratio((primary_pct, 100 - primary_pct) if secondary_pct is None else (primary_pct, secondary_pct))
    if (p_pct, s_pct) == (70, 30):
        return WEIGHTED_SCHEDULE_70_30
    g = math.gcd(p_pct, s_pct)
    p = p_pct // g
    s = s_pct // g
    total = p + s
    out: list[int] = []
    used_p = 0
    for step_idx in range(1, total + 1):
        if used_p * total < step_idx * p:
            out.append(0)
            used_p += 1
        else:
            out.append(1)
    return tuple(out)


def read_pool_ratio(home: Path | str | None = None, provider: str = 'openai-codex') -> tuple[int, int]:
    """Read configured weighted pool ratio for a provider (defaults to 70/30)."""
    cfg = _read_json_unlocked(pool_config_path(home), {})
    raw_ratios = cfg.get('ratios') if isinstance(cfg, dict) else None
    ratios: dict[str, Any] = raw_ratios if isinstance(raw_ratios, dict) else {}
    raw = ratios.get(provider)
    if raw is not None:
        try:
            return normalize_pool_ratio(raw)
        except ValueError:
            pass
    if provider == 'openai-codex':
        cmode = read_codex_mode(home)
        raw_c = cmode.get('ratio') if isinstance(cmode, dict) else None
        if raw_c is not None:
            try:
                return normalize_pool_ratio(raw_c)
            except ValueError:
                pass
    elif provider == 'antigravity-subscription-directsdk':
        amode = _read_json_unlocked(agy_controls_dir(home) / 'mode.json', {})
        raw_a = amode.get('ratio') if isinstance(amode, dict) else None
        if raw_a is not None:
            try:
                return normalize_pool_ratio(raw_a)
            except ValueError:
                pass
    return DEFAULT_WEIGHTED_RATIO


def read_pool_config(home: Path | str | None = None) -> dict[str, Any]:
    """Return full weighted-pool configuration (per-provider ratios, presets, bounds)."""
    codex_ratio = read_pool_ratio(home, 'openai-codex')
    agy_ratio = read_pool_ratio(home, 'antigravity-subscription-directsdk')
    return {
        'ratios': {
            'openai-codex': [codex_ratio[0], codex_ratio[1]],
            'antigravity-subscription-directsdk': [agy_ratio[0], agy_ratio[1]],
        },
        'default_ratio': [DEFAULT_WEIGHTED_RATIO[0], DEFAULT_WEIGHTED_RATIO[1]],
        'presets': [[p, s] for p, s in POOL_RATIO_PRESETS],
        'min_pct': POOL_RATIO_MIN_PCT,
        'max_pct': POOL_RATIO_MAX_PCT,
    }


def write_pool_ratio(
    home: Path | str | None,
    provider: str,
    ratio: Any,
) -> tuple[int, int]:
    """Persist a validated custom weighted pool ratio for a provider."""
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError('provider is required.')
    prov = provider.strip()
    norm = normalize_pool_ratio(ratio)
    path = pool_config_path(home)
    with portable_file_lock(path, timeout=5.0):
        cfg = _read_json_unlocked(path, {})
        if not isinstance(cfg, dict):
            cfg = {}
        ratios = cfg.get('ratios')
        if not isinstance(ratios, dict):
            ratios = {}
            cfg['ratios'] = ratios
        ratios[prov] = [norm[0], norm[1]]
        cfg['updated_at'] = now_iso()
        _write_json_atomic(path, cfg)
    # Keep legacy provider mode files in sync when present
    if prov == 'openai-codex':
        cpath = codex_mode_path(home)
        with portable_file_lock(cpath, timeout=5.0):
            cdoc = _read_json_unlocked(cpath, {})
            if isinstance(cdoc, dict) and cdoc:
                cdoc['ratio'] = [norm[0], norm[1]]
                cdoc['updated_at'] = now_iso()
                _write_json_atomic(cpath, cdoc)
    elif prov == 'antigravity-subscription-directsdk':
        apath = agy_controls_dir(home) / 'mode.json'
        with portable_file_lock(apath, timeout=5.0):
            adoc = _read_json_unlocked(apath, {})
            if isinstance(adoc, dict) and adoc:
                adoc['ratio'] = [norm[0], norm[1]]
                adoc['updated_at'] = now_iso()
                _write_json_atomic(apath, adoc)
    return norm


# ---------------------------------------------------------------------------
# Codex mode persistence (preserves pool_ab / pool_ba + configured ratio cleanly)
# ---------------------------------------------------------------------------

def read_codex_mode(home: Path | str | None = None) -> dict[str, Any]:
    return _read_json_unlocked(codex_mode_path(home), {})


def write_codex_mode(
    home: Path | str | None,
    mode: str,
    *,
    primary: str | None = None,
    primary_id: str | None = None,
    ratio: Any = None,
) -> None:
    if primary is None:
        primary = 'B' if mode in ('b_first', 'pool_ba') else 'A'
    effective_ratio = normalize_pool_ratio(ratio) if ratio is not None else read_pool_ratio(home, 'openai-codex')
    payload: dict[str, Any] = {
        'mode': mode,
        'primary': primary,
        'ratio': [effective_ratio[0], effective_ratio[1]],
        'updated_at': now_iso(),
    }
    if primary_id:
        payload['primary_id'] = str(primary_id)
    path = codex_mode_path(home)
    with portable_file_lock(path, timeout=5.0):
        _write_json_atomic(path, payload)
    if ratio is not None:
        write_pool_ratio(home, 'openai-codex', effective_ratio)


def resolve_codex_primary_id(home: Path | str | None, deduped: dict[str, Any]) -> str | None:
    """Resolve canonical row id for the configured Codex primary (migrating legacy slot letters)."""
    canonical = deduped.get('canonical') or []
    if not canonical:
        return None
    id_set = {str(item['row'].get('id') or '') for item in canonical if item['row'].get('id')}
    key_to_id = {item['key']: str(item['row'].get('id') or '') for item in canonical if item['row'].get('id')}
    cmode = read_codex_mode(home)
    pid = cmode.get('primary_id')
    if isinstance(pid, str) and pid in id_set:
        return pid
    pkey = cmode.get('primary')
    if isinstance(pkey, str) and pkey in key_to_id:
        return key_to_id[pkey]
    return str(canonical[0]['row'].get('id') or '') or None


# ---------------------------------------------------------------------------
# Clock-priming + 70/30 weighted pool selector
# ---------------------------------------------------------------------------

def select_weighted_pool_slot(
    home: Path | str | None,
    provider: str,
    available_keys: list[str],
    primary_key: str,
    *,
    now: float | None = None,
    record: bool = True,
    legacy_key_map: dict[str, str] | None = None,
    ratio: Any = None,
) -> tuple[str | None, str]:
    """Select next account key/id for a pooled provider using clock-priming + configured split.

    Returns (selected_key, reason) where reason is one of:
      'none' | 'failover_sole' | 'clock_prime' | 'weighted_<p>_<s>' (e.g. 'weighted_70_30', 'weighted_50_50')
    """
    # Deduplicate preserving order
    avail: list[str] = []
    for k in available_keys:
        if k and k not in avail:
            avail.append(k)
    if not avail:
        return None, 'none'

    p_pct, s_pct = normalize_pool_ratio(ratio) if ratio is not None else read_pool_ratio(home, provider)
    schedule = build_weighted_schedule(p_pct, s_pct)
    weighted_reason = f'weighted_{p_pct}_{s_pct}'

    ts = time.time() if now is None else float(now)
    state_file = pool_state_path(home)

    def _migrate_primed(primed: dict[str, Any]) -> None:
        if not legacy_key_map:
            return
        for legacy_k, stable_id in legacy_key_map.items():
            if legacy_k in primed and legacy_k != stable_id and stable_id not in primed:
                primed[stable_id] = primed[legacy_k]

    if len(avail) == 1:
        only = avail[0]
        if record:
            fd = _with_file_lock(state_file, timeout=5.0)
            try:
                state = _read_json_unlocked(state_file, {})
                pstate = state.setdefault(provider, {})
                primed = pstate.setdefault('window_primed_at', {})
                _migrate_primed(primed)
                if ts - float(primed.get(only, 0.0) or 0.0) >= CLOCK_PRIME_WINDOW_SECONDS:
                    primed[only] = ts
                pstate['last_selected'] = only
                pstate['last_reason'] = 'failover_sole'
                pstate['last_selected_at'] = ts
                _write_json_atomic(state_file, state)
            finally:
                _release_file_lock(fd)
        return only, 'failover_sole'

    if primary_key in avail:
        ordered = [primary_key] + [k for k in avail if k != primary_key]
    else:
        ordered = list(avail)

    fd = _with_file_lock(state_file, timeout=5.0)
    try:
        state = _read_json_unlocked(state_file, {})
        pstate = state.setdefault(provider, {})
        primed = pstate.setdefault('window_primed_at', {})
        _migrate_primed(primed)

        # Phase 1: Clock-priming — ensure every healthy account's 5-hour window is started
        # together (primary first, then secondary/others) before entering the weighted loop.
        chosen: str | None = None
        reason = weighted_reason
        for key in ordered:
            last_primed = float(primed.get(key, 0.0) or 0.0)
            if ts - last_primed >= CLOCK_PRIME_WINDOW_SECONDS:
                chosen = key
                reason = 'clock_prime'
                if record:
                    primed[key] = ts
                break

        # Phase 2: All healthy accounts primed within current 5-hour window -> configured weighted schedule.
        if chosen is None:
            step = int(pstate.get('weighted_step', 0) or 0)
            slot_kind = schedule[step % len(schedule)]
            if slot_kind == 0:
                chosen = ordered[0]
            else:
                secondaries = ordered[1:]
                sec_cursor = int(pstate.get('secondary_cursor', 0) or 0)
                chosen = secondaries[sec_cursor % len(secondaries)]
                if record:
                    pstate['secondary_cursor'] = (sec_cursor + 1) % len(secondaries)
            if record:
                pstate['weighted_step'] = (step + 1) % len(schedule)

        if record:
            pstate['last_selected'] = chosen
            pstate['last_reason'] = reason
            pstate['last_selected_at'] = ts
            pstate['ratio'] = [p_pct, s_pct]
            _write_json_atomic(state_file, state)
        return chosen, reason
    finally:
        _release_file_lock(fd)


# ---------------------------------------------------------------------------
# Per-chat session bindings + runtime failover status
# ---------------------------------------------------------------------------

def _normalize_session_ids(session_ids: Iterable[str | None]) -> list[str]:
    out: list[str] = []
    for raw in session_ids:
        if isinstance(raw, str):
            val = raw.strip()
            if val and val not in out:
                out.append(val)
    return out


def current_session_ids() -> list[str]:
    """Read durable + runtime session ids for the current turn from Hermes ContextVars."""
    ids: list[str] = []
    try:
        from gateway.session_context import get_session_env
        for var in ('HERMES_SESSION_ID', 'HERMES_UI_SESSION_ID', 'HERMES_SESSION_KEY'):
            val = get_session_env(var, '')
            if isinstance(val, str) and val.strip() and val.strip() not in ids:
                ids.append(val.strip())
    except Exception:
        for var in ('HERMES_SESSION_ID', 'HERMES_UI_SESSION_ID', 'HERMES_SESSION_KEY'):
            val = os.environ.get(var, '').strip()
            if val and val not in ids:
                ids.append(val)
    if not ids:
        try:
            from hermes_logging import _session_id_var
            val = _session_id_var.get('')
            if isinstance(val, str) and val.strip():
                ids.append(val.strip())
        except Exception:
            pass
    return ids


def _find_binding_key(bindings: dict[str, Any], session_ids: list[str]) -> str | None:
    for sid in session_ids:
        if sid in bindings:
            return sid
    for key, rec in bindings.items():
        if not isinstance(rec, dict):
            continue
        aliases = rec.get('aliases')
        if isinstance(aliases, list):
            for sid in session_ids:
                if sid in aliases:
                    return key
    return None


def read_session_bindings(home: Path | str | None = None) -> dict[str, Any]:
    data = _read_json_unlocked(bindings_path(home), {'version': 1, 'bindings': {}, 'runtime': {}})
    if not isinstance(data.get('bindings'), dict):
        data['bindings'] = {}
    if not isinstance(data.get('runtime'), dict):
        data['runtime'] = {}
    data.setdefault('version', 1)
    return data


def get_session_binding(
    home: Path | str | None,
    session_ids: Iterable[str | None],
    provider: str,
) -> dict[str, Any] | None:
    ids = _normalize_session_ids(session_ids)
    if not ids or not provider:
        return None
    data = read_session_bindings(home)
    bindings = data['bindings']
    key = _find_binding_key(bindings, ids)
    if not key:
        return None
    rec = bindings.get(key)
    if not isinstance(rec, dict):
        return None
    providers = rec.get('providers')
    if not isinstance(providers, dict):
        return None
    account = providers.get(provider)
    if not isinstance(account, str) or not account.strip():
        return None
    provider_ids = rec.get('provider_ids') if isinstance(rec.get('provider_ids'), dict) else {}
    account_id = provider_ids.get(provider)
    clean_id = account_id.strip() if isinstance(account_id, str) and account_id.strip() else None
    return {
        'session_key': key,
        'provider': provider,
        'account': account.strip(),
        'account_id': clean_id,
        'aliases': list(rec.get('aliases') or []),
        'updated_at': rec.get('updated_at'),
    }


def set_session_binding(
    home: Path | str | None,
    *,
    session_id: str | None = None,
    stored_session_id: str | None = None,
    provider: str,
    account: str | None,
    account_id: str | None = None,
) -> dict[str, Any]:
    ids = _normalize_session_ids([stored_session_id, session_id])
    if not ids:
        raise ValueError('At least one of stored_session_id or session_id is required.')
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError('provider is required.')
    provider = provider.strip()
    clean_acct = account.strip() if isinstance(account, str) else ''
    clean_id = account_id.strip() if isinstance(account_id, str) and account_id.strip() else None
    clearing = (not clean_acct) or clean_acct.lower() == 'auto'

    path = bindings_path(home)
    fd = _with_file_lock(path, timeout=5.0)
    try:
        data = read_session_bindings(home)
        bindings = data['bindings']
        runtime = data['runtime']
        existing_key = _find_binding_key(bindings, ids)
        canonical_key = (stored_session_id or '').strip() or existing_key or ids[0]

        # If a binding existed under runtime session_id and we now know stored_session_id,
        # migrate it cleanly under stored_session_id while keeping runtime id as an alias.
        if existing_key and existing_key != canonical_key:
            old_rec = bindings.pop(existing_key, {})
            target_rec = bindings.get(canonical_key) or {}
            merged_providers = {**(old_rec.get('providers') or {}), **(target_rec.get('providers') or {})}
            merged_ids = {**(old_rec.get('provider_ids') or {}), **(target_rec.get('provider_ids') or {})}
            merged_aliases = _normalize_session_ids([*(old_rec.get('aliases') or []), *(target_rec.get('aliases') or []), existing_key, *ids])
            merged_aliases = [a for a in merged_aliases if a != canonical_key]
            bindings[canonical_key] = {
                'providers': merged_providers,
                'provider_ids': merged_ids,
                'aliases': merged_aliases,
                'updated_at': now_iso(),
            }
            if existing_key in runtime:
                old_rt = runtime.pop(existing_key, {})
                runtime[canonical_key] = {**old_rt, **(runtime.get(canonical_key) or {})}

        rec = bindings.get(canonical_key) or {'providers': {}, 'provider_ids': {}, 'aliases': []}
        providers = dict(rec.get('providers') or {})
        provider_ids = dict(rec.get('provider_ids') or {})
        aliases = [a for a in _normalize_session_ids([*(rec.get('aliases') or []), *ids]) if a != canonical_key]

        if clearing:
            providers.pop(provider, None)
            provider_ids.pop(provider, None)
            if providers:
                bindings[canonical_key] = {
                    'providers': providers,
                    'provider_ids': provider_ids,
                    'aliases': aliases,
                    'updated_at': now_iso(),
                }
            else:
                bindings.pop(canonical_key, None)
        else:
            providers[provider] = clean_acct
            if clean_id:
                provider_ids[provider] = clean_id
            else:
                provider_ids.pop(provider, None)
            bindings[canonical_key] = {
                'providers': providers,
                'provider_ids': provider_ids,
                'aliases': aliases,
                'updated_at': now_iso(),
            }

        # Clear stale failover notice for this (session, provider) whenever the user updates the pin.
        if isinstance(runtime.get(canonical_key), dict):
            runtime[canonical_key].pop(provider, None)
            if not runtime[canonical_key]:
                runtime.pop(canonical_key, None)
        _LAST_SESSION_RUNTIME_CACHE.pop((str(path), canonical_key, provider), None)

        data['updated_at'] = now_iso()
        _write_json_atomic(path, data)
        return {
            'session_key': canonical_key,
            'aliases': aliases,
            'provider': provider,
            'account': None if clearing else clean_acct,
            'account_id': None if clearing else clean_id,
            'bindings': bindings,
            'runtime': runtime,
        }
    finally:
        _release_file_lock(fd)


def record_session_runtime(
    home: Path | str | None,
    *,
    session_ids: Iterable[str | None],
    provider: str,
    pinned: str | None,
    active: str | None,
    active_label: str | None = None,
    failed_over: bool = False,
    reason: str | None = None,
) -> None:
    ids = _normalize_session_ids(session_ids)
    if not ids or not provider:
        return
    path = bindings_path(home)
    eff_reason = reason if failed_over else None
    desired_sig = (pinned, active, bool(failed_over), eff_reason)
    cache_key = (str(path), ids[0], provider)
    if _LAST_SESSION_RUNTIME_CACHE.get(cache_key) == desired_sig and path.is_file():
        return
    try:
        fd = _with_file_lock(path, timeout=2.0)
    except TimeoutError:
        return
    try:
        data = read_session_bindings(home)
        bindings = data['bindings']
        runtime = data['runtime']
        key = _find_binding_key(bindings, ids) or ids[0]
        # Keep runtime aliases synced if a binding exists
        aliases_changed = False
        if key in bindings and isinstance(bindings[key], dict):
            old_aliases = list(bindings[key].get('aliases') or [])
            aliases = [a for a in _normalize_session_ids([*old_aliases, *ids]) if a != key]
            if aliases != old_aliases:
                bindings[key]['aliases'] = aliases
                aliases_changed = True
        sess_rt = runtime.get(key)
        existing_entry = sess_rt.get(provider) if isinstance(sess_rt, dict) else None
        if (
            not aliases_changed
            and isinstance(existing_entry, dict)
            and existing_entry.get('pinned') == pinned
            and existing_entry.get('active') == active
            and bool(existing_entry.get('failed_over')) == bool(failed_over)
            and existing_entry.get('reason') == eff_reason
        ):
            _LAST_SESSION_RUNTIME_CACHE[cache_key] = desired_sig
            _LAST_SESSION_RUNTIME_CACHE[(str(path), key, provider)] = desired_sig
            return
        if not isinstance(sess_rt, dict):
            sess_rt = {}
            runtime[key] = sess_rt
        sess_rt[provider] = {
            'pinned': pinned,
            'active': active,
            'active_label': active_label,
            'failed_over': bool(failed_over),
            'reason': eff_reason,
            'updated_at': now_iso(),
        }
        # Bound total runtime entries to avoid unbounded growth (keep newest 200 sessions)
        if len(runtime) > 200:
            for stale_key in list(runtime.keys())[:-200]:
                if stale_key not in bindings:
                    runtime.pop(stale_key, None)
        _write_json_atomic(path, data)
        _LAST_SESSION_RUNTIME_CACHE[cache_key] = desired_sig
        _LAST_SESSION_RUNTIME_CACHE[(str(path), key, provider)] = desired_sig
    finally:
        _release_file_lock(fd)


# ---------------------------------------------------------------------------
# Claude multi-account discovery + cooldowns (zero secret leaks)
# ---------------------------------------------------------------------------

def _claude_dir_metadata(config_dir: Path) -> dict[str, Any]:
    """Inspect a Claude config dir for login presence + safe email/uuid metadata."""
    candidates = [config_dir / '.claude.json', config_dir.parent / '.claude.json' if config_dir.name == '.claude' else None]
    creds_file = config_dir / '.credentials.json'
    email = None
    account_uuid = None
    billing_type = None
    has_json_login = False
    for cand in candidates:
        if cand is None or not cand.is_file():
            continue
        try:
            doc = json.loads(cand.read_text(encoding='utf-8'))
            oa = doc.get('oauthAccount') if isinstance(doc, dict) else None
            if isinstance(oa, dict) and (oa.get('accountUuid') or oa.get('emailAddress')):
                has_json_login = True
                email = oa.get('emailAddress') if isinstance(oa.get('emailAddress'), str) else None
                account_uuid = oa.get('accountUuid') if isinstance(oa.get('accountUuid'), str) else None
                billing_type = oa.get('billingType') if isinstance(oa.get('billingType'), str) else None
                break
        except (OSError, ValueError):
            continue
    has_creds = creds_file.is_file() and creds_file.stat().st_size > 10
    return {
        'saved': bool(has_creds or has_json_login),
        'email': email,
        'account_uuid': account_uuid,
        'billing_type': billing_type,
    }


def discover_claude_accounts(home: Path | str | None = None, *, default_claude_dir: Path | None = None) -> list[dict[str, Any]]:
    """Discover linked Claude subscription accounts across account-controls/claude/accounts/* + ~/.claude."""
    accounts: list[dict[str, Any]] = []
    seen_uuids: set[str] = set()
    seen_dirs: set[str] = set()

    # Cooldown state
    cstate = _read_json_unlocked(claude_state_path(home), {})
    cooldowns = cstate.get('cooldowns') if isinstance(cstate.get('cooldowns'), dict) else {}
    now_ts = time.time()

    def _cooldown_iso(slot_key: str) -> str | None:
        until = cooldowns.get(slot_key)
        if isinstance(until, (int, float)) and until > now_ts:
            return datetime.fromtimestamp(until, tz=timezone.utc).isoformat()
        return None

    # 1. Explicit isolated Claude slots under account-controls/claude/accounts/<slot>
    root = claude_accounts_root(home)
    if root.is_dir():
        for child in sorted(root.iterdir(), key=lambda p: p.name):
            if not child.is_dir() or child.name.startswith('.'):
                continue
            meta = _claude_dir_metadata(child)
            if not meta['saved']:
                continue
            key = child.name
            real_dir = str(child.resolve())
            seen_dirs.add(real_dir)
            if meta['account_uuid']:
                seen_uuids.add(meta['account_uuid'])
            cd = _cooldown_iso(key)
            accounts.append({
                'key': key,
                'id': f'claude:{key}',
                'label': meta['email'] or f'Claude {key}',
                'config_dir': str(child),
                'status': 'cooldown' if cd else 'ok',
                'cooldown_until': cd,
                'saved': True,
                'default': False,
            })

    # 2. Default ~/.claude login (included unless already represented by a slot with same accountUuid)
    default_dir = default_claude_dir if default_claude_dir is not None else (Path.home() / '.claude')
    if default_dir.is_dir():
        real_def = str(default_dir.resolve())
        meta = _claude_dir_metadata(default_dir)
        if meta['saved'] and real_def not in seen_dirs and (not meta['account_uuid'] or meta['account_uuid'] not in seen_uuids):
            key = 'default' if any(a['key'] == 'A' for a in accounts) else 'A'
            cd = _cooldown_iso(key)
            accounts.insert(0, {
                'key': key,
                'id': f'claude:{key}',
                'label': meta['email'] or 'Claude subscription (default)',
                'config_dir': str(default_dir),
                'status': 'cooldown' if cd else 'ok',
                'cooldown_until': cd,
                'saved': True,
                'default': True,
            })

    return accounts


def mark_claude_slot_cooldown(
    home: Path | str | None,
    slot_key: str,
    cooldown_seconds: float = CLAUDE_COOLDOWN_DEFAULT_SECONDS,
) -> None:
    path = claude_state_path(home)
    fd = _with_file_lock(path)
    try:
        state = _read_json_unlocked(path, {})
        cooldowns = state.setdefault('cooldowns', {})
        if not isinstance(cooldowns, dict):
            cooldowns = {}
            state['cooldowns'] = cooldowns
        now_ts = time.time()
        # Prune expired
        cooldowns = {k: v for k, v in cooldowns.items() if isinstance(v, (int, float)) and v > now_ts}
        cooldowns[slot_key] = now_ts + float(cooldown_seconds)
        state['cooldowns'] = cooldowns
        state['updated_at'] = now_iso()
        _write_json_atomic(path, state)
    finally:
        _release_file_lock(fd)


def resolve_claude_account_for_session(
    home: Path | str | None = None,
    *,
    session_ids: Iterable[str | None] | None = None,
    exclude_keys: set[str] | None = None,
) -> dict[str, Any] | None:
    """Resolve which Claude account config_dir this turn should use, with auto-failover."""
    accounts = discover_claude_accounts(home)
    if not accounts:
        return None
    excluded = set(exclude_keys or set())
    sids = _normalize_session_ids(session_ids if session_ids is not None else current_session_ids())
    binding = get_session_binding(home, sids, 'claude-subscription-directsdk-experimental')
    pinned_key = binding['account'] if binding else None

    healthy = [a for a in accounts if a['key'] not in excluded and a['status'] == 'ok']
    candidates = healthy or [a for a in accounts if a['key'] not in excluded] or accounts

    if pinned_key:
        pinned_healthy = next((a for a in healthy if a['key'] == pinned_key), None)
        if pinned_healthy is not None:
            record_session_runtime(
                home,
                session_ids=sids,
                provider='claude-subscription-directsdk-experimental',
                pinned=pinned_key,
                active=pinned_healthy['key'],
                active_label=pinned_healthy['label'],
                failed_over=False,
            )
            return {**pinned_healthy, 'pinned': pinned_key, 'failed_over': False}
        # Pinned account is in cooldown or excluded -> auto-failover to another healthy account
        alt = next((a for a in healthy if a['key'] != pinned_key), None)
        if alt is not None:
            record_session_runtime(
                home,
                session_ids=sids,
                provider='claude-subscription-directsdk-experimental',
                pinned=pinned_key,
                active=alt['key'],
                active_label=alt['label'],
                failed_over=True,
                reason=f'Pinned Claude {pinned_key} unavailable; auto-failed over to {alt["key"]}.',
            )
            return {**alt, 'pinned': pinned_key, 'failed_over': True}
        # Fallback to pinned even if cooling down when no healthy alternative exists
        pinned_any = next((a for a in accounts if a['key'] == pinned_key), None)
        if pinned_any is not None:
            return {**pinned_any, 'pinned': pinned_key, 'failed_over': False}

    chosen = candidates[0]
    return {**chosen, 'pinned': None, 'failed_over': False}


# ---------------------------------------------------------------------------
# Unified multi-provider account discovery (safe metadata only, zero secrets)
# ---------------------------------------------------------------------------

def _reset_iso(value: Any) -> str | None:
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
        except (ValueError, OverflowError, OSError):
            return None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _plugins_enabled_set(config: dict[str, Any] | None) -> set[str] | None:
    if not isinstance(config, dict):
        return None
    plugins = config.get('plugins')
    if not isinstance(plugins, dict):
        return None
    enabled = plugins.get('enabled')
    if isinstance(enabled, list):
        return {str(x).strip() for x in enabled if isinstance(x, str) and x.strip()}
    return None


def _agy_consumer_detected(home: Path, config: dict[str, Any] | None = None) -> tuple[bool, bool]:
    """Return (pin_supported, pool_supported) for Antigravity based on installed plugin + resolver."""
    plugin_dirs = [home / 'plugins' / 'antigravity-subscription-directsdk']
    root_home = root_hermes_home()
    try:
        if root_home != home and home.resolve().parent == (root_home / 'profiles').resolve():
            plugin_dirs.append(root_home / 'plugins' / 'antigravity-subscription-directsdk')
    except OSError:
        pass
    plugin_present = any((d / 'process.py').is_file() for d in plugin_dirs)
    enabled_set = _plugins_enabled_set(config)
    plugin_enabled = plugin_present and (enabled_set is None or 'antigravity-subscription-directsdk' in enabled_set)

    resolver_env = os.environ.get('HERMES_ACCOUNT_RESOLVER', '').strip()
    resolver_candidates = []
    if resolver_env:
        resolver_candidates.append(Path(resolver_env))
    found_in_path = shutil.which('hermes-account-resolve')
    if found_in_path:
        resolver_candidates.append(Path(found_in_path))
    resolver_candidates.append(Path.home() / '.local' / 'bin' / 'hermes-account-resolve')
    resolver_ok = any(p.is_file() and (os.name == 'nt' or os.access(p, os.X_OK)) for p in resolver_candidates)

    # Antigravity process.py invokes hermes-account-resolve for both pin and pool routing.
    if plugin_enabled and resolver_ok:
        return True, True
    return False, False


def _claude_consumer_detected() -> bool:
    # No bundled Hermes plugin currently calls resolve_claude_account_for_session in core.
    # Only report pin support when an explicit consumer signals it.
    return os.environ.get('HERMES_CLAUDE_PIN_CONSUMER', '').strip() == '1'


def discover_installed_provider_plugins() -> list[dict[str, Any]]:
    """Discover user-installed Hermes model-provider plugins via public providers API."""
    try:
        from providers import list_providers, provider_source
        from providers.base import ProviderProfile
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    try:
        profiles = list_providers()
    except Exception:
        return []
    for prof in profiles:
        name = str(getattr(prof, 'name', '') or '').strip()
        if not name:
            continue
        try:
            src = provider_source(name)
        except Exception:
            src = None
        has_hook = type(prof).fetch_account_usage is not ProviderProfile.fetch_account_usage
        if src != 'user':
            continue
        display = str(getattr(prof, 'display_name', '') or '').strip() or name
        out.append({
            'provider': name,
            'label': display,
            'plugin_source': src,
            'auth_type': getattr(prof, 'auth_type', None),
            'has_usage_hook': has_hook,
        })
    out.sort(key=lambda item: item['provider'])
    return out


def _claude_pool_has_setup_token(auth: dict[str, Any]) -> bool:
    pool_map = auth.get('credential_pool') if isinstance(auth.get('credential_pool'), dict) else {}
    rows = pool_map.get('claude-subscription-directsdk-experimental')
    if not isinstance(rows, list):
        return False
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw = str(row.get('api_key') or row.get('access_token') or '')
        if raw.startswith('sk-ant-oat') or str(row.get('label') or '').lower().startswith('setup-token'):
            return True
    return False


def discover_all_providers(
    home: Path | str | None = None,
    *,
    agy_accounts_obj: Any = None,
    default_claude_dir: Path | None = None,
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Auto-detect every linked Hermes provider and installed subscription plugin (metadata only)."""
    base = Path(home) if home is not None else default_hermes_home()
    auth_path = base / 'auth.json'
    auth = _read_json_unlocked(auth_path, {})
    pool_map = auth.get('credential_pool') if isinstance(auth.get('credential_pool'), dict) else {}
    installed_plugins = discover_installed_provider_plugins()
    plugin_by_name = {p['provider']: p for p in installed_plugins}

    providers_out: list[dict[str, Any]] = []
    seen_providers: set[str] = set()

    # 1. OpenAI Codex (principal-deduped)
    codex_rows = pool_map.get('openai-codex')
    if isinstance(codex_rows, list) and codex_rows:
        deduped = dedupe_codex_rows(codex_rows)
        cmode = read_codex_mode(base).get('mode')
        accts = []
        for item in deduped['canonical']:
            row = item['row']
            accts.append({
                'key': item['key'],
                'id': row.get('id'),
                'label': row.get('label') or f"Account {item['key']}",
                'status': row.get('last_status', 'unknown'),
                'cooldown_until': _reset_iso(row.get('last_error_reset_at')),
                'disabled': bool(row.get('disabled')),
            })
        providers_out.append({
            'provider': 'openai-codex',
            'label': 'OpenAI Codex',
            'kind': 'credential_pool',
            'mode': cmode,
            'pool_ratio': list(read_pool_ratio(base, 'openai-codex')),
            'capabilities': {
                'pin': len(accts) >= 1,
                'pool': len(accts) >= 2,
                'switch': len(accts) >= 2,
            },
            'accounts': accts,
            'ignored_duplicates': deduped['ignored_duplicates'],
        })
        seen_providers.add('openai-codex')

    # 2. Antigravity (auto-discover all saved slots under antigravity/accounts/*)
    agy_accts: list[dict[str, Any]] = []
    agy_mode = None
    agy_live = None
    agy_workers_detectable = Path('/proc').is_dir()
    if agy_accounts_obj is not None:
        st = agy_accounts_obj.status()
        agy_mode = st.get('mode')
        agy_live = st.get('active')
        if 'workers_detectable' in st:
            agy_workers_detectable = bool(st.get('workers_detectable'))
        for a in st.get('accounts', []):
            if a.get('saved'):
                agy_accts.append({
                    'key': a['key'],
                    'id': f"antigravity:{a['key']}",
                    'label': f"Antigravity {a['key']} ({a.get('role', 'slot')})",
                    'status': 'ok',
                    'live': bool(a.get('live')),
                    'cooldown_until': None,
                })
    else:
        aroot = agy_controls_dir(base) / 'accounts'
        try:
            agy_live = (aroot / 'active').read_text(encoding='utf-8').strip()
        except OSError:
            agy_live = None
        agy_mode = _read_json_unlocked(agy_controls_dir(base) / 'mode.json', {}).get('mode')
        astate = _read_json_unlocked(agy_controls_dir(base) / 'state.json', {})
        acooldowns = astate.get('cooldowns') if isinstance(astate.get('cooldowns'), dict) else {}
        now_ts = time.time()
        if aroot.is_dir():
            for child in sorted(aroot.iterdir(), key=lambda p: p.name):
                if not child.is_dir() or child.name.startswith('.'):
                    continue
                tok = child / '.gemini' / 'antigravity-cli' / 'antigravity-oauth-token'
                if tok.is_file() and tok.stat().st_size > 10:
                    cd_until = acooldowns.get(child.name)
                    in_cd = isinstance(cd_until, (int, float)) and cd_until > now_ts
                    agy_accts.append({
                        'key': child.name,
                        'id': f'antigravity:{child.name}',
                        'label': f"Antigravity {child.name} ({'main' if child.name == 'A' else 'secondary' if child.name == 'B' else 'slot'})",
                        'status': 'cooldown' if in_cd else 'ok',
                        'live': child.name == agy_live,
                        'cooldown_until': _reset_iso(cd_until) if in_cd else None,
                    })
    if agy_accts:
        agy_pin, agy_pool = _agy_consumer_detected(base, config=config)
        providers_out.append({
            'provider': 'antigravity-subscription-directsdk',
            'label': plugin_by_name.get('antigravity-subscription-directsdk', {}).get('label') or 'Antigravity (Google)',
            'kind': 'isolated_home',
            'mode': agy_mode,
            'active': agy_live,
            'pool_ratio': list(read_pool_ratio(base, 'antigravity-subscription-directsdk')),
            'has_usage_hook': True,
            'capabilities': {
                'pin': agy_pin and len(agy_accts) >= 1,
                'pool': agy_pool and len(agy_accts) >= 2,
                'switch': agy_workers_detectable and len(agy_accts) >= 2,
            },
            'accounts': agy_accts,
        })
        seen_providers.add('antigravity-subscription-directsdk')

    # 3. Claude subscription (isolated slots + ~/.claude + credential_pool + installed plugin)
    claude_accts = discover_claude_accounts(base, default_claude_dir=default_claude_dir)
    claude_pool_rows = pool_map.get('claude-subscription-directsdk-experimental')
    claude_pool_rows = claude_pool_rows if isinstance(claude_pool_rows, list) else []
    claude_plugin = plugin_by_name.get('claude-subscription-directsdk-experimental')
    if claude_accts or claude_pool_rows or claude_plugin:
        claude_pin = _claude_consumer_detected()
        merged_claude_accts = [
            {
                'key': a['key'],
                'id': a['id'],
                'label': a['label'],
                'status': a['status'],
                'cooldown_until': a['cooldown_until'],
                'default': a['default'],
            }
            for a in claude_accts
        ]
        if not merged_claude_accts and claude_pool_rows:
            for idx, row in enumerate(claude_pool_rows):
                if not isinstance(row, dict):
                    continue
                rid = str(row.get('id') or f'pool-{idx}')
                merged_claude_accts.append({
                    'key': rid,
                    'id': rid,
                    'label': str(row.get('label') or f'Claude account {idx + 1}'),
                    'status': row.get('last_status') or 'ok',
                    'cooldown_until': _reset_iso(row.get('last_error_reset_at')),
                    'default': idx == 0,
                })
        providers_out.append({
            'provider': 'claude-subscription-directsdk-experimental',
            'label': (claude_plugin or {}).get('label') or 'Claude Subscription',
            'kind': 'claude_config_dir' if claude_accts else 'provider_plugin',
            'mode': 'fill_first',
            'has_usage_hook': True,
            'uses_setup_token': _claude_pool_has_setup_token(auth),
            'capabilities': {
                'pin': claude_pin and len(merged_claude_accts) >= 1,
                'pool': False,
                'switch': False,
            },
            'accounts': merged_claude_accts,
        })
        seen_providers.add('claude-subscription-directsdk-experimental')

    # 4. Any OTHER linked providers in auth.json credential_pool (auto-detected!)
    for prov, rows in sorted(pool_map.items()):
        if prov in seen_providers or not isinstance(rows, list) or not rows:
            continue
        accts = []
        for idx, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            rid = str(row.get('id') or f'row-{idx}')
            label = str(row.get('label') or f'Account {idx + 1}')
            accts.append({
                'key': rid,
                'id': rid,
                'label': label,
                'status': row.get('last_status', 'unknown'),
                'cooldown_until': _reset_iso(row.get('last_error_reset_at')),
                'disabled': bool(row.get('disabled')),
            })
        if accts:
            pmeta = plugin_by_name.get(prov) or {}
            providers_out.append({
                'provider': prov,
                'label': pmeta.get('label') or prov,
                'kind': 'credential_pool',
                'mode': None,
                'has_usage_hook': bool(pmeta.get('has_usage_hook') or prov in ('anthropic', 'openrouter')),
                'capabilities': {
                    'pin': len(accts) >= 1,
                    'pool': False,
                    'switch': False,
                },
                'accounts': accts,
            })
            seen_providers.add(prov)

    # 5. Any OTHER user-installed Hermes provider plugins (e.g. google-ai-ultra, custom subscription plugins)
    for pmeta in installed_plugins:
        prov = pmeta['provider']
        if prov in seen_providers or not pmeta.get('has_usage_hook'):
            continue
        providers_out.append({
            'provider': prov,
            'label': pmeta['label'],
            'kind': 'provider_plugin',
            'mode': None,
            'has_usage_hook': True,
            'capabilities': {
                'pin': False,
                'pool': False,
                'switch': False,
            },
            'accounts': [],
        })
        seen_providers.add(prov)

    return providers_out
