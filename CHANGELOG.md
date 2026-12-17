# Changelog

All notable changes to **Accounts & Limits** are documented in this file.

## [5.2.0]

- Restore the original cards, meters, tabs and detailed analytics layout. Add separate profile and subscription controls. Repair Desktop SDK calls and keep Market and standalone routes distinct.
- Compare periods and sharing profiles, show local report budget alerts, project cost and known allowance windows, and export CSV or XLSX.
- Standalone: isolate explicit chat bindings from ambient session IDs and record verified usage in a profile-local hourly ledger. No account attribution is inferred from historical provider totals.
- Market: active profile by default, sharing controls, read-only account history where available. No agent runtime overrides.

### Added
- **YTD & Custom Date Range Analytics (`dashboard/usage_analytics.py`, `catalog/dashboard/usage_analytics.py`, `desktop/plugin.js`, `catalog/desktop/plugin.js`, `accounts_usage_cli.py`):** Added `ytd` (year-to-date) and `custom` (`start_date`/`end_date` `YYYY-MM-DD`) analytics windows alongside `24h`, `7d`, `30d`, and `90d`, with inline date pickers, range validation, `retention_clipped` notices, and CLI `--start-date` / `--end-date` flags.
- **Codex Auto-Failover Supervisor Patch (`integrations/codex/`):** Updated `first-response.patch`, `README.md`, and `test_watchdog.py` so `codex-stall-supervisor.py` defaults to `--account auto` (preserving automatic `B → B → A` failover on first-response stalls while pinning the owning `accountSlot` on thread resume).

### Fixed
- **Catalog Desktop Analytics Field Alignment (`catalog/desktop/plugin.js`):** Mapped `by_source`, `by_model`, `time_zone`, and source `id` fields directly from `/analytics/summary` so Local Sources and Per-Model Breakdown render consistently in the Catalog edition.

## [5.0.0] - 2026-12-09

### Added
- **90-day Cost, Token & Cache Analytics (`dashboard/usage_analytics.py`):** T3 Code-inspired multi-source local usage analytics across **Hermes Agent** (all profiles' `state.db`), **Codex CLI**, **Claude Code**, **OpenCode**, **Pi Agent**, **Grok Build**, and **Antigravity** — with `24h`, `7d`, `30d`, and `90d` windows, IANA timezone DST-safe hourly/daily bucketing, prompt cache hit-rate metrics, API-equivalent USD cost estimation, and an incremental mtime/size local retention cache (default 92 days, configurable from 7–3650 days or `unlimited`).
- **Custom Model Pricing, Aliases & Filtering:** Configure per-model USD/1M overrides (`input_per_m`, `cached_input_per_m`, `cache_write_per_m`, `output_per_m`), `Map to` alias normalization, include/exclude model filters, and per-source scanner toggles via `GET/POST /analytics/config`, the Desktop UI, or the companion skill CLI.
- **User-Configurable Weighted Pooling Ratios:** Replace fixed `70/30` with per-provider configurable primary/secondary splits (`50/50`, `60/40`, `70/30`, `80/20`, `90/10` presets or any custom `5–95%` integer split summing to 100) persisted in `$HERMES_HOME/account-controls/pool-config.json`, exposed via `POST /pool/ratio`, optional `pool_ratio` on `POST /mode` and `POST /antigravity/mode`, and live `PoolRatioControl` widgets in the Desktop UI — while preserving 5-hour clock priming and 100% auto-failover.
- **Machine Inventory & Companion Shareable Skill (`skills/accounts-limits/`):** Bundled `SKILL.md` + `scripts/accounts_usage_cli.py` and `GET /inventory` endpoint so anyone installing the plugin + skill on their own machine or VPS can automatically discover every active subscription/account, inspect live limits, query 90-day analytics, and adjust weighted pool ratios from chat or CLI with zero secrets printed.
- **Desktop UI Analytics Tab:** Top-level `Limits & Routing` and `Cost & Tokens (90d)` tabs with KPI cards, interactive hourly/daily bar chart, clickable local-source filter cards, per-model breakdown table with unpriced-model badges, and inline pricing/alias/retention settings.

### Changed
- `install.sh`, `Install-Windows.ps1`, and `build-windows.py` now bundle and install `dashboard/usage_analytics.py` and the companion `skills/accounts-limits` skill automatically.
- Dynamic ratio formatting across status pills, composer picker labels, Codex/Antigravity cards, and CLI output (default remains `70/30`).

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
