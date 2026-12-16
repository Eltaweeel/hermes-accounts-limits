# Accounts & Limits for Hermes (`v5.1.0`)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../LICENSE)

![Accounts & Limits Banner](../docs/banner.png)

Unified multi-provider account inventory, **live subscription limits**, **weighted ratio previews**, and **90-day cost, token & prompt-cache analytics** for **Hermes Desktop** and **Hermes Agent**.

## Choose the right host and scope

- **Market:** use `catalog/` for both the Desktop UI and the connected host's backend. Install from Hermes Market and enable on the serving profile. For remote use, the laptop displays the connected server's usage; nothing merges the laptop and server databases. Switch the Desktop connection to change machines. Do not mix the standalone UI and the Market backend: `/accounts` is a standalone route. If the page shows 404, verify the connection, profile and both editions, then reload Desktop plugins and retry.
- **Standalone:** use the repository root on both sides only if you need additional account routing controls. The installers at the repository root install the standalone edition, not the Market edition.
- **Analytics → Hermes profiles:** active only by default. Choose one profile, a set (exactly those checked), or all sharing profiles on this installation, including future eligible profiles. Explicitly opening the picker lists eligible names. Existing all-profile opt-ins are retained. The selection persists for this viewing profile; it does not switch your account or conversation. For only those profiles' totals, also filter the source to **Hermes**. CLI logs belong to the host user, not a Hermes profile.
- To opt out of discovery and aggregation by other updated profiles, turn off sharing **in the profile you want to hide**. The setting is local to the plugin, not an OS permission. It does not erase original records, previously exported data, or caches held by offline or older readers. Other updated readers re-evaluate it when they next refresh. Upgrade all readers before relying on it.
- **YTD** starts January 1 in the selected timezone. **Custom** uses inclusive calendar dates. Check retention before interpreting a long range (92 days by default). Increasing retention cannot restore deleted logs. Cost is an API-equivalent estimate, not an invoice; account rows are not necessarily unique subscriptions. Provider-level windows cannot be attributed to individual pool rows unless Hermes supplies that information.

## What's Included in the Catalog Edition

This catalog edition (`subdir: catalog`) uses **public Hermes plugin surfaces only** — zero core runtime overrides, zero direct credential file reads, and zero external network calls of its own:

- **Limits & Routing (`Limits & Routing` tab):**
  - Automatically discovers every linked provider and pooled account in the active Hermes profile via `agent.credential_pool.read_credential_pool` (account labels, status badges, priority, and request counts only — tokens and secrets are stripped).
  - Account labels follow the public credential entry, not its current pool position. Unlabelled entries use their stable row ID when available. This edition does not inspect native CLI logins or infer A/B aliases. Limits are provider snapshots, not proof of which account handled a request.
  - Displays live subscription allowance windows (5-hour & weekly progress bars + reset countdowns) via Hermes's public `agent.account_usage.fetch_account_usage(..., read_only=True)` API.
  - Switch pool routing strategies (`fill_first`, `round_robin`, `least_used`, `random`) through Hermes's public `hermes_cli.config.set_config_value` API.
  - Configure **per-provider weighted pool ratios** with one-click presets (`50/50`, `60/40`, `70/30`, `80/20`, `90/10`) or any custom `5–95%` integer primary/secondary split summing to `100`, complete with a deterministic interleaved slot schedule preview. Saved ratios are previews only; they do not enforce weighted routing in Hermes.
- **Cost, Token & Cache Analytics (`Cost & Tokens` tab):**
  - **Hermes only** excludes machine-wide CLI usage. **Profiles · Pricing & filters → Choose profiles** sets an exact selection or all eligible profiles. Profiles are eligible for others’ opt-in queries by default; switch **Shared (on)** to **Private (off)** on each profile you want to hide.
  - Local read-only usage analytics across **Hermes Agent** (active profile's `state.db` by default; other profiles opt-in), **Codex CLI**, **Claude Code**, **OpenCode**, **Pi Agent**, **Grok Build**, and **Antigravity**.
  - `24h` (hourly), `7d`, `30d`, `90d`, `YTD` (year-to-date), and `Custom` date range (`start_date`/`end_date`) DST-safe IANA timezone bar charts with `Cost (USD)` and `Tokens` views.
  - Prompt cache hit-rate KPIs, API-equivalent USD cost estimation, interactive source filter cards, and per-model breakdown table.
  - Built-in **Pricing & Filters** panel: configurable local retention cache (default `92 days`, up to `unlimited`), per-source toggles, custom per-model USD/1M token pricing overrides, `Map to` model alias rules, and include/exclude model filters.
- **Native Hermes Desktop Integration:**
  - Left navigation rail entry (`Accounts & Limits`), `Ctrl+K` Command Palette action (`Open Accounts & Limits`), and bottom-right status bar chip.
  - Adapts automatically to Hermes Desktop's Light and Dark themes using native CSS variables.
  - Isolates caches and queries per active connection and profile; shows an explicit notice if a remote gateway does not have the backend installed.

## Screenshots

| Limits & Routing | 90-Day Cost & Token Analytics |
| --- | --- |
| ![Limits & Routing](../docs/screenshots/limits-and-routing.png) | ![90-Day Analytics](../docs/screenshots/analytics-90d.png) |

![Analytics Settings & Theme Support](../docs/screenshots/pricing-and-filters.png)

## Disclosures (Catalog Admission Rule 13)

- **No core overrides (Rule 9):** Registers no agent tools, hooks, middleware, or runtime patches to Hermes core.
- **No direct credential access (Rule 11):** Never reads `.env`, `auth.json`, browser profiles, keychains, or vendor CLI login tokens directly. Account metadata and live usage windows come exclusively through Hermes's public `agent.credential_pool.read_credential_pool` and `agent.account_usage.fetch_account_usage(..., read_only=True)` APIs, with all secret/token fields stripped before returning responses.
- **Read-only local usage files scanned for 90-day analytics:** Numeric token/model usage counters only (never prompts, message text, or credentials) from:
  - Hermes SQLite `state.db` (`session_model_usage` and `sessions` numeric columns; active profile `$HERMES_HOME/state.db` only by default, with sibling/root profiles opt-in via `include_other_profiles`)
  - Codex CLI transcripts (`$CODEX_HOME/sessions/**/*.jsonl` or `~/.codex/sessions/**/*.jsonl`)
  - Claude Code transcripts (`$CLAUDE_CONFIG_DIR/projects/**/*.jsonl` or `~/.claude/projects/**/*.jsonl`)
  - OpenCode, Pi Agent, Grok Build, and Antigravity local usage logs when present on the machine
- **Local files written:**
  - `$HERMES_HOME/account-controls/pool-config.json` — per-provider weighted pool ratio settings
  - `$HERMES_HOME/account-controls/analytics-config.json` — profile scope, sharing preference, retention, enabled sources, custom pricing, model aliases, and model filters. The picker and opted-in readers consult other profiles’ local sharing settings in this file before listing them or reading their SQLite usage
  - `$HERMES_HOME/account-controls/usage-history-cache.json` — incremental mtime/size local usage rollup cache
  - `$HERMES_HOME/config.yaml` — only `credential_pool_strategies.<provider>` when you explicitly click a strategy button (via `hermes_cli.config.set_config_value`)
- **Network, shell, background processes & telemetry:** Makes no direct third-party HTTP calls of its own (live limits delegate to Hermes's `agent.account_usage.fetch_account_usage`), runs no shell commands or background daemons, contains no self-updating code, and collects zero telemetry.

## Standalone Edition

Need live gateway-side weighted ratio enforcement, per-chat composer account pinning with automatic failover, or the bundled terminal CLI skill? See the [repository root README](../README.md) for the standalone installation.

## License

Released under the [MIT License](../LICENSE).
