"""Read-only Antigravity subscription quota adapter; no inference or credential access."""
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

SETTINGS = None  # optional Path override for tests
WORK = None      # optional Path override for tests
GROUPS = ('Gemini Models', 'Claude and GPT models')
WINDOWS = ('Weekly Limit Remaining', 'Five Hour Limit Remaining')
# A fresh/idle account reports only its weekly row until a five-hour window
# starts, so each group's weekly row is required and its five-hour row optional.
REQUIRED_WINDOW = 'Weekly Limit Remaining'
_PASSTHROUGH_ENV_KEYS = (
    'HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'ALL_PROXY',
    'http_proxy', 'https_proxy', 'no_proxy', 'all_proxy',
    'SSL_CERT_FILE', 'SSL_CERT_DIR', 'REQUESTS_CA_BUNDLE', 'NODE_EXTRA_CA_CERTS',
    'SYSTEMROOT', 'USERPROFILE', 'COMSPEC', 'PATHEXT', 'TEMP', 'TMP',
)


def _resolve_settings_path(home_dir: Path) -> Path:
    if SETTINGS is not None:
        return Path(SETTINGS)
    env_path = os.environ.get('HERMES_AGY_SETTINGS', '').strip()
    if env_path:
        return Path(env_path)
    candidate = home_dir / '.local' / 'share' / 'antigravity-subscription' / 'settings.json'
    if candidate.is_file():
        return candidate
    return Path.home() / '.local' / 'share' / 'antigravity-subscription' / 'settings.json'


def _resolve_work_dir() -> Path:
    if WORK is not None:
        return Path(WORK)
    try:
        from hermes_constants import get_hermes_home
        hermes_home = Path(get_hermes_home())
    except Exception:
        env_home = os.environ.get('HERMES_HOME', '').strip()
        hermes_home = Path(env_home) if env_home else (Path.home() / '.hermes')
    return hermes_home / 'cache' / 'scratch' / 'antigravity-login'


def _resolve_agy_bin() -> str:
    env_bin = os.environ.get('HERMES_AGY_BIN', '').strip()
    if env_bin:
        return env_bin
    found = shutil.which('agy')
    if found:
        return found
    candidate = Path.home() / '.local' / 'bin' / 'agy'
    if candidate.is_file():
        return str(candidate)
    return 'agy'


def _build_agy_env(home_dir: Path) -> dict[str, str]:
    local_bin = str(Path.home() / '.local' / 'bin')
    default_path = os.defpath or '/usr/local/bin:/usr/bin:/bin'
    base_path = os.environ.get('PATH', default_path)
    parts = [p for p in base_path.split(os.pathsep) if p]
    path_env = f'{local_bin}{os.pathsep}{base_path}' if local_bin not in parts else base_path
    env: dict[str, str] = {
        'HOME': str(home_dir),
        'PATH': path_env,
        'LANG': 'C.UTF-8',
        'TERM': 'xterm-256color',
    }
    for key in _PASSTHROUGH_ENV_KEYS:
        val = os.environ.get(key)
        if val:
            env[key] = val
    if os.name == 'nt':
        env['USERPROFILE'] = str(home_dir)
    return env


class AntigravityQuotaError(ValueError):
    """Quota failure carrying a curated, non-secret reason safe to surface in UI."""

    def __init__(self, safe_reason: str):
        super().__init__(safe_reason)
        self.safe_reason = safe_reason


def _classify_agy_error(returncode: int, stderr: str, stdout: str) -> str:
    combined = f'{stderr}\n{stdout}'.lower()
    if any(tok in combined for tok in ('eligibility check failed', 'not eligible for antigravity', 'verify your account')):
        return 'Antigravity account requires Google eligibility/verification; verify the account in a browser and sign in again.'
    if any(tok in combined for tok in ('not logged in', 'login required', 'unauthenticated', 'unauthorized', 'invalid_grant')):
        return 'Antigravity login expired or missing; sign in to this slot again.'
    if returncode == 124:
        return 'Antigravity quota check timed out.'
    return 'Subscription quota query failed'


def parse_usage(text):
    found = {}
    for line in text.splitlines():
        fields = line.split('\t')
        if len(fields) != 4 or fields[0] not in GROUPS or fields[1] not in WINDOWS:
            continue
        group, window, value, reset = fields
        val_clean = value.strip()
        # When a group's weekly limit hits 0%, agy reports the 5-hour window as
        # 'disabled' with an empty reset timestamp. Skip optional disabled rows
        # so the active weekly/other group quotas still display.
        if val_clean.lower() == 'disabled' and window != REQUIRED_WINDOW:
            continue
        if (group, window) in found or not re.fullmatch(r'(?:100|\d{1,2})(?:\.\d+)?%', val_clean):
            raise ValueError('Invalid subscription quota')
        remaining = float(val_clean[:-1])
        if not 0 <= remaining <= 100:
            raise ValueError('Invalid subscription quota')
        stamp = datetime.fromisoformat(reset.replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            raise ValueError('Missing reset timezone')
        found[group, window] = {'label': f'{group} · {window}', 'group': group,
                                'used_percent': 100 - remaining, 'remaining_percent': remaining,
                                'resets_at': stamp.isoformat(), 'scope': 'antigravity-subscription'}
    if any((g, REQUIRED_WINDOW) not in found for g in GROUPS):
        raise ValueError('Incomplete subscription quota')
    return [found[g, w] for g in GROUPS for w in WINDOWS if (g, w) in found]


def fetch_antigravity(home=None):
    """Run agy /usage for the login stored under ``home`` (default: current user's home)."""
    home_dir = Path(home) if home is not None else Path.home()
    settings_path = _resolve_settings_path(home_dir)
    settings = json.loads(settings_path.read_text(encoding='utf-8'))
    if settings.get('modelProvider') != '' or settings.get('useG1Credits') is not False:
        raise ValueError('Subscription-only settings not confirmed')
    work_dir = _resolve_work_dir()
    work_dir.mkdir(parents=True, exist_ok=True)
    agy_bin = _resolve_agy_bin()
    cmd = [agy_bin, '--settings', str(settings_path), '--print', '/usage']
    timeout_bin = shutil.which('timeout')
    if timeout_bin:
        cmd = [timeout_bin, '--signal=TERM', '--kill-after=5s', '30s', *cmd]
    try:
        result = subprocess.run(
            cmd,
            cwd=work_dir,
            env=_build_agy_env(home_dir),
            capture_output=True,
            text=True,
            timeout=40,
        )
    except subprocess.TimeoutExpired:
        raise AntigravityQuotaError('Antigravity quota check timed out.') from None
    if result.returncode:
        raise AntigravityQuotaError(_classify_agy_error(result.returncode, result.stderr or '', result.stdout or ''))
    return {'windows': parse_usage(result.stdout), 'fetched_at': datetime.now(timezone.utc).isoformat()}
