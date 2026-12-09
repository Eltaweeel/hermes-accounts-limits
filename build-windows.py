"""Build distributable ZIPs for Accounts & Limits (zero auth/logs/personal data)."""
from pathlib import Path
import hashlib
import json
import zipfile

VERSION = '5.0.0'
ROOT = Path(__file__).resolve().parent
DIST = ROOT / 'dist'

WINDOWS_UI_FILES = [
    'plugin.yaml',
    'LICENSE',
    'desktop/plugin.js',
    'Install-Windows.ps1',
    'WINDOWS-INSTALL.md',
]

FULL_SHAREABLE_FILES = [
    'plugin.yaml',
    'LICENSE',
    '__init__.py',
    'plugin_init.py',
    'dashboard/manifest.json',
    'dashboard/plugin_api.py',
    'dashboard/account_controls_runtime.py',
    'dashboard/antigravity_quota.py',
    'dashboard/usage_analytics.py',
    'desktop/plugin.js',
    'skills/accounts-limits/SKILL.md',
    'skills/accounts-limits/scripts/accounts_usage_cli.py',
    'install.sh',
    'Install-Windows.ps1',
    'README.md',
    'WINDOWS-INSTALL.md',
    'CHANGELOG.md',
    'SECURITY.md',
]


def build_zip(zip_path: Path, files: list[str], checksum_name: str, *, root: Path = ROOT) -> dict[str, str]:
    checksums: dict[str, str] = {}
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for rel in files:
            p = root / rel
            data = p.read_bytes()
            checksums[rel] = hashlib.sha256(data).hexdigest()
            info = zipfile.ZipInfo(rel)
            info.compress_type = zipfile.ZIP_DEFLATED
            if rel.endswith('.sh') or rel.endswith('accounts_usage_cli.py'):
                info.external_attr = 0o100755 << 16
            else:
                info.external_attr = 0o100644 << 16
            zf.writestr(info, data)
        meta = json.dumps({'version': VERSION, 'files': checksums}, indent=2).encode('utf-8')
        zf.writestr(checksum_name, meta)
    return checksums


def main() -> None:
    DIST.mkdir(parents=True, exist_ok=True)
    win_zip = DIST / 'hermes-accounts-limits-windows.zip'
    win_sums = build_zip(win_zip, WINDOWS_UI_FILES, 'windows-checksums.json')
    (DIST / 'windows-checksums.json').write_text(
        json.dumps({'version': VERSION, 'files': win_sums}, indent=2) + '\n',
        encoding='utf-8',
    )
    print('Built Windows UI ZIP:', win_zip)

    share_zip = DIST / f'hermes-accounts-limits-v{VERSION}.zip'
    build_zip(share_zip, FULL_SHAREABLE_FILES, 'checksums.json')
    print('Built Full Shareable ZIP:', share_zip)


if __name__ == '__main__':
    main()
