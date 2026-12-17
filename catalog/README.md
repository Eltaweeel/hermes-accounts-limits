# Accounts & Limits for Hermes (`v5.2.0`)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../LICENSE)

![Accounts & Limits Banner](../docs/banner.png)

Unified multi-provider account inventory, **live subscription limits**, **weighted ratio previews**, and **90-day cost, token & prompt-cache analytics** for **Hermes Desktop** and **Hermes Agent**.

## Choose the right host and scope

### 5.2 · Reading a report

- Use **Hermes profiles** for active only, an exact selection, or all sharing profiles on the connected host. Use **Subscription** separately to inspect accounts. A display filter never changes routing. Subscription-level analytics require the active profile and Hermes source. We do not assign provider totals to a subscription, infer past use from a pin, or merge names across machines.
- The comparison uses the preceding equal-length calendar range (or the preceding 24 hourly buckets). Missing previous activity is not a measured zero. Profile rows include Hermes only. A 30-day projection extrapolates the displayed range, including partial days, when priced and not clipped. Limit estimates assume a constant pace in recognized five-hour or weekly windows; they are not provider guarantees.
- The USD budget applies to the **displayed report**, not a bill or a spending cap. In-app alerts start at 80% and 100%; zero disables them. Unpriced models can make estimates too low. CSV and Excel exports contain separate breakdowns of the same total; do not sum across sections.
- On request, native file saves stage a private report in `$HERMES_HOME/account-controls/exports/` on the serving host. Each save removes staged reports older than a day and keeps at most ten, including the new one. Delete unneeded copies manually; privacy changes cannot recall exported reports. Older hosts may instead provide a copyable result. Only the active profile’s `account-controls/account-hours.sqlite3` is consulted for a subscription filter, if present. No account data is read from another profile’s ledger.

**Market boundary.** This edition does not install a runtime observer or route individual chats. It can filter by verified observations previously recorded on this profile by the standalone edition. A fresh Market installation with provider-only historical counters shows account history as unavailable. Use the provider filter instead.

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
