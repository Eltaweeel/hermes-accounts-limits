# Accounts & Limits — Windows Install (v4.2.0)

## What's new in 4.2.0
- **Portable backend & Windows compatibility:** Cross-platform file locking (`msvcrt` on Windows, `fcntl` on POSIX), portable `config.yaml` updates, and platform-aware Antigravity worker detection (`/proc` unavailable on Windows disables live Antigravity token swaps safely instead of failing).
- **Native Radix composer menu:** Portaled `DropdownMenu` opens cleanly above the composer pill with automatic viewport edge collision handling, vertical scroll cap (`--radix-dropdown-menu-content-available-height`), and crisp light/dark theme styling.
- **Honest remote-gateway UX:** Connects cleanly across multiple gateways and profiles; if a remote gateway does not have the backend plugin installed (HTTP 404), the UI stops polling, hides the composer picker, and displays an explicit install notice.
- **N-account Codex & one-click recovery:** Supports 1, 2, or N Codex accounts, stable row-ID per-chat pinning, and one-click recovery (`POST /recover`) if an interrupted routing write leaves a pending marker.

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
