# Changelog

All notable changes to **Accounts & Limits** are documented in this file.

## [4.2.0] - 2026-12-08

### Added
- **Cross-platform portability:** Portable file locking (`fcntl` on POSIX, `msvcrt` on Windows, with process-local `RLock`), thread-unique atomic writes, and a non-POSIX `config.yaml` strategy patch path.
- **Safe `config.yaml` initialization & recovery:** Preflight check before creating recovery markers, automatic insertion of `credential_pool_strategies` / `openai-codex` when absent, and `POST /recover` (+ UI recovery button) to restore priorities and clear interrupted markers.
- **N-account Codex routing:** Generalized `POST /mode` accepting `{strategy, primary, revision}` alongside legacy `a_first` / `b_first` / `pool_ab` / `pool_ba` aliases; UI renders priority and pool buttons for any number of Codex accounts.
- **Runtime hook health & version detection:** Gateway hooks record `runtime-hooks.json` with plugin version and seam info; `/status` and `/accounts` surface staleness/version mismatch and the Desktop UI displays an actionable warning banner.
- **Provider capability reporting:** `/accounts` exposes per-provider `capabilities` (`pin`, `pool`, `usage`, `live_switch`); `POST /session-binding` rejects unpinnable providers with HTTP 422 and the composer menu marks read-only providers accordingly.
- **Degraded remote-gateway UX:** HTTP 404 on a remote gateway stops polling, hides the composer picker, updates the status chip (`backend not installed`), and shows an explicit install notice.
- **Reverse-proxy origin awareness:** Write CSRF guard honors Hermes's configured public URL (`resolve_public_url`) alongside `request.base_url`.
- **Packaging & CI:** Unified `4.2.0` versioning across manifests, `CHANGELOG.md`, `SECURITY.md`, GitHub Actions CI, and `dist/`-scoped checksum output in `build-windows.py`.

### Changed
- **Stable per-chat pin & primary identity:** Session pins, primary account selection, and 5-hour clock-priming state are keyed by stable credential row IDs (migrating legacy slot letters automatically on read).
- **Scoped hook patching:** Runtime hooks prefer `_strategy_pick` / `_record_pick` seams when available, deduplicate duplicate-principal Codex rows across selection and mid-turn `_rotate_to`, scope 70/30 weighted pooling to configured providers (default `openai-codex`), and deduplicate runtime status writes on the hot path.
- **Honest UI sections:** Unlinked Antigravity and Claude sections and summary pills are hidden when absent from `/accounts`, and `/usage` only auto-queries linked providers.
- **Antigravity safety:** Worker process scan filters by current UID (`st_uid == os.getuid()`), detects missing `/proc` (`workers_detectable`), prunes token backups to the most recent 10, and preserves proxy/SSL/Windows environment variables in `antigravity_quota.py`.
- **Sanitized diagnostics:** Internal failures log only a short reference ID and exception class (never raw messages or credentials) and return the reference ID in 503 responses.
- **Namespaced internal module loading:** Uses `accounts_limits._runtime` with safe rollback on failed `exec_module`.

## [4.1.0] - 2026-12-08

### Added
- Native `@hermes/plugin-sdk` Radix `DropdownMenu` composer account picker with automatic edge collision handling and light/dark theme fidelity.
- Multi-profile and multi-gateway support with strict profile/origin guards and zero hardcoded personal account names.
- MIT license, `install.sh`, `Install-Windows.ps1`, and dual ZIP packaging.

## [4.0.0] - 2026-12-03

### Added
- Unified multi-provider catalog (Codex, Antigravity, Claude, and other linked providers).
- 70/30 weighted pooling with 5-hour clock-priming and seamless auto-failover.
- Per-chat account pinning and sidebar session badges.
