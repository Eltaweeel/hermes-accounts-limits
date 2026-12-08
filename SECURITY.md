# Security Policy

## Credential & Data Handling
- **No secrets in API responses or logs:** Accounts & Limits reads local credential metadata (IDs, labels, cooldown timestamps, and read-only usage snapshots) and never returns OAuth access tokens, refresh tokens, or API keys in HTTP responses, recovery markers, or logs.
- **Sanitized error logging:** Unexpected backend exceptions log only a randomly generated reference ID and exception class name so provider SDK errors that embed tokens cannot leak into logs or client UI.
- **Write protection:** All state-changing HTTP routes (`POST /mode`, `POST /recover`, `POST /session-binding`, `POST /antigravity/select`, `POST /antigravity/mode`) enforce profile scope checks, `Origin`/`Referer`/`Sec-Fetch-Site` same-origin validation, and revision concurrency checks.
- **Atomic file writes & safe permissions:** State files and token swaps use atomic same-directory replacement with `0o600` permissions on POSIX hosts.
- **Antigravity process isolation:** Antigravity worker detection filters `/proc` entries to the current user ID (`st_uid == os.getuid()`) and refuses live token swaps when `/proc` is unavailable.

## Privacy Note
Account labels stored in your local `auth.json` and Claude account metadata (such as your local subscription email if present in `~/.claude.json`) are displayed in your own Hermes Desktop UI over your authenticated Hermes connection. No telemetry or external analytics are sent anywhere by this plugin.

## Reporting a Vulnerability
If you discover a security issue, please report it privately via GitHub Security Advisories on this repository rather than opening a public issue with exploit details.
