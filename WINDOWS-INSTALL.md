# Accounts & Limits — Windows Install (v5.0.0)

## What's new in 5.0.0
- **90-day Cost, Token & Cache Analytics:** New `Cost & Tokens (90d)` tab scanning Hermes Agent (`state.db` across profiles), Codex CLI, Claude Code, OpenCode, Pi Agent, Grok Build, and Antigravity — with `24h`/`7d`/`30d`/`90d` windows, hourly/daily bar charts, prompt cache hit rates, API-equivalent USD cost estimation, custom model pricing overrides, `Map to` aliases, and configurable local cache retention.
- **User-configurable weighted pooling:** Choose `50/50`, `60/40`, `70/30`, `80/20`, `90/10`, or any custom `5–95%` primary/secondary split per provider directly from the UI or CLI while keeping 5-hour clock priming and 100% auto-failover.
- **Bundled companion skill:** `Install-Windows.ps1` automatically installs the `accounts-limits` skill + CLI into `$HermesHome\skills\accounts-limits` when present in the package.
- **All v4.2.0 reliability features preserved:** Portable `msvcrt` file locking, native Radix light/dark composer picker, honest remote-gateway 404 handling, N-account Codex routing, and one-click recovery (`POST /recover`).

## Install on Windows
Extract the ZIP, open PowerShell in the extracted folder, and run:
```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Install-Windows.ps1
```
Options:
- `-HermesHome 'D:\YourHermesHome'` — install into a custom `HERMES_HOME`
- `-DesktopOnly` — install only the Desktop UI (recommended when Hermes Desktop connects to a remote Linux/macOS gateway)
- `-SkipEnable` — skip automatically running `hermes plugins enable accounts-limits`

Then in Hermes Desktop:
1. Press **Ctrl+K** and run **Reload desktop plugins**.
2. Enable **Accounts & Limits** in **Settings → Plugins**.
3. Make sure the full plugin is also installed and enabled on your Hermes gateway host.
