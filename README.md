# Accounts & Limits for Hermes (`v5.2.0`)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Unified multi-account visibility, **user-configurable weighted pooling** with 5-hour clock priming, per-chat account pinning with automatic failover, **90-day cost & token analytics**, live subscription usage limits, and a **companion shareable Hermes skill** for **Hermes Agent** and **Hermes Desktop**.

## Choose the right host and scope

### 5.2 · Reading a report

- Use **Hermes profiles** for active only, an exact selection, or all sharing profiles on the connected host. Use **Subscription** separately to inspect accounts. A display filter never changes routing. Subscription-level analytics require the active profile and Hermes source. We do not assign provider totals to a subscription, infer past use from a pin, or merge names across machines.
- The comparison uses the preceding equal-length calendar range (or the preceding 24 hourly buckets). Missing previous activity is not a measured zero. Profile rows include Hermes only. A 30-day projection extrapolates the displayed range, including partial days, when priced and not clipped. Limit estimates assume a constant pace in recognized five-hour or weekly windows; they are not provider guarantees.
- The USD budget applies to the **displayed report**, not a bill or a spending cap. In-app alerts start at 80% and 100%; zero disables them. Unpriced models can make estimates too low. CSV and Excel exports contain separate breakdowns of the same total; do not sum across sections.
- On request, native file saves stage a private report in `$HERMES_HOME/account-controls/exports/` on the serving host. Each save removes staged reports older than a day and keeps at most ten, including the new one. Delete unneeded copies manually; privacy changes cannot recall exported reports. Older hosts may instead provide a copyable result. Only the active profile’s `account-controls/account-hours.sqlite3` is consulted for a subscription filter, if present. No account data is read from another profile’s ledger.

**Standalone chat routing.** In a chat with a session ID, use the composer account menu to pin a Codex entry or select Auto to return that chat to its pool. The choice is keyed to the chat and provider, not the global default. It affects future selections, never an in-flight reply. If unavailable, the pool can fail over. This needs the standalone plugin loaded **in the agent process** with a compatible Hermes version. Host isolation cannot rebind the agent; do not weaken isolation to work around that. The standalone observer records hourly model and token counts using a hash of the provider and stable entry ID only when the agent binding and dispatched key agree. It skips ambiguous, fallback and combined advisor responses. The ledger contains no prompts, credentials, or session IDs. Disabling the Hermes source stops new observations. Retention limits reads and the next observation prunes older rows. Counts are observed coverage, not a reconstruction of historical billing.

- **Market:** use `catalog/` for both the Desktop UI and the connected host's backend. Install from Hermes Market and enable on the serving profile. For remote use, the laptop displays the connected server's usage; nothing merges the laptop and server databases. Switch the Desktop connection to change machines. Do not mix the standalone UI and the Market backend: `/accounts` is a standalone route. If the page shows 404, verify the connection, profile and both editions, then reload Desktop plugins and retry.
- **Standalone:** use the repository root on both sides only if you need additional account routing controls. The installers at the repository root install the standalone edition, not the Market edition.
- **Analytics → Hermes profiles:** active only by default. Choose one profile, a set (exactly those checked), or all sharing profiles on this installation, including future eligible profiles. Explicitly opening the picker lists eligible names. Existing all-profile opt-ins are retained. The selection persists for this viewing profile; it does not switch your account or conversation. For only those profiles' totals, also filter the source to **Hermes**. CLI logs belong to the host user, not a Hermes profile.
- To opt out of discovery and aggregation by other updated profiles, turn off sharing **in the profile you want to hide**. The setting is local to the plugin, not an OS permission. It does not erase original records, previously exported data, or caches held by offline or older readers. Other updated readers re-evaluate it when they next refresh. Upgrade all readers before relying on it.
- **YTD** starts January 1 in the selected timezone. **Custom** uses inclusive calendar dates. Check retention before interpreting a long range (92 days by default). Increasing retention cannot restore deleted logs. Cost is an API-equivalent estimate, not an invoice; account rows are not necessarily unique subscriptions. Provider-level windows cannot be attributed to individual pool rows unless Hermes supplies that information.

## Maintaining one release

Edit the shared analytics implementation in `dashboard/usage_analytics.py` and run `python tools/sync_analytics.py`. CI checks the shared body and both package versions. The Market adapter stays self-contained and uses only public Hermes interfaces. Release the committed `catalog/` directory at one immutable Git SHA on every host; updating the official Market pin requires a separate catalog review.

## Codex account identity and stalled delegations

The full edition matches Codex pool identities to unambiguous native CLI slots. It reads local CLI login claims for this match; set `HERMES_ACCOUNT_CLI_ANCHORS=0` to disable it. Explicit `HERMES_ACCOUNT_SLOT_MAP` label mappings take precedence. Changing priority does not rename an account. Existing ID-backed chat pins keep their account, including when a slot is relettered; old letter-only pins follow the letter. Stale usage results and routing forms are invalidated on a remap.

The [optional relay integration](integrations/codex/) covers first-response stalls and `--account auto` supervisor failover, exercised with Codex CLI 0.177.4. It is not part of the plugin installer or the Market catalog edition. The catalog uses public account metadata only; pool position is not a CLI slot.

## Features
- **Automatic account discovery on any machine & profile:** Discovers linked accounts on the active Hermes gateway and profile (OpenAI Codex, Antigravity, Claude, and other providers in `auth.json`) — works with 1, 2, or N accounts and any account labels. Unlinked provider sections stay hidden.
- **Cost, Token & Cache Analytics (`Cost & Tokens (90d)` tab & `/analytics/summary`):** T3 Code-inspired local usage analytics across **Hermes Agent** (active profile's `state.db` by default; other profiles opt-in via `include_other_profiles`), **Codex CLI**, **Claude Code**, **OpenCode**, **Pi Agent**, **Grok Build**, and **Antigravity**. Includes `24h`, `7d`, `30d`, `90d`, `YTD` (year-to-date), and `Custom` date range (`start_date`/`end_date`) windows, IANA timezone DST-safe hourly/daily bar charts, prompt cache hit-rate metrics, API-equivalent USD cost estimation, configurable local retention cache (default `92 days`, up to `unlimited`), custom model pricing overrides, `Map to` model aliases, and include/exclude model filters.
- **User-configurable weighted pooling + 5-hour clock priming:** Primes both rolling 5-hour windows early, splits new selections by your chosen primary/secondary ratio (presets `50/50`, `60/40`, `70/30`, `80/20`, `90/10` or any custom `5–95%` integer split summing to `100`, configured independently per provider), deduplicates duplicate-principal Codex rows without modifying `auth.json`, and fails over 100% seamlessly when an account hits its limit.
- **Bundled companion Hermes skill (`skills/accounts-limits/`):** Installed automatically by `install.sh` and `Install-Windows.ps1`. Lets any user ask Hermes in chat — or run `accounts_usage_cli.py` directly on their VPS/workstation — to inventory all active subscriptions and accounts, check live limits, inspect 90-day cost/token analytics, or update weighted pool ratios with zero secrets ever printed.
- **Per-chat account pinning in the composer:** Native portaled Radix `DropdownMenu` matching Hermes Desktop's light and dark themes, keyed by stable credential row IDs so slot re-ordering never silently redirects a pinned chat. Auto-failover stays active on quota exhaustion with a live badge.
- **Safe routing updates & one-click recovery:** Preflights `config.yaml` before mutating `auth.json`, creates `credential_pool_strategies` automatically when absent, and exposes `POST /recover` (plus a UI recovery button) if an interrupted update ever leaves a pending lock marker.
- **Multi-gateway & multi-profile ready:** Switching Hermes Desktop connections or profiles isolates all caches and mutations by connection + profile. On remote gateways where the backend plugin is not installed (HTTP 404), the UI stops polling, hides the composer picker, and displays an explicit install notice.
- **Runtime hook health visibility:** Surfaces whether gateway runtime hooks are active or version-mismatched right inside the Accounts & Limits page.
- **Zero secrets & MIT licensed:** Contains no credentials, tokens, or personal account names.

## Platform Support

| Platform | Desktop UI | Backend API & Codex Routing | Antigravity Live Token Swap |
| --- | --- | --- | --- |
| **Linux** | Full | Full | Full (`/proc` worker detection) |
| **macOS** | Full | Full | Read-only quota + pool mode (no `/proc` live swap) |
| **Windows** | Full | Full (portable `msvcrt` locking) | Read-only quota + pool mode (no `/proc` live swap) |

## Quick Install

### Option 1: Git clone (Linux / macOS)
```bash
git clone https://github.com/Eltaweeel/hermes-accounts-limits.git
cd hermes-accounts-limits
bash install.sh
```
Options:
- `--hermes-home /path/to/.hermes` — install into a custom `HERMES_HOME`
- `--desktop-only` — install only the Desktop UI (for connecting to a remote Hermes gateway)
- `--skip-enable` — skip running `hermes plugins enable accounts-limits`

### Option 2: Windows (PowerShell)
Clone the repository or extract the release ZIP, open PowerShell in the folder, and run:
```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Install-Windows.ps1
```
Options:
- `-HermesHome 'D:\Custom\.hermes'` — install into a custom `HERMES_HOME`
- `-DesktopOnly` — install only the Desktop UI (recommended if your Hermes gateway runs on a remote Linux/macOS host)
- `-SkipEnable` — skip running `hermes plugins enable accounts-limits`

### Option 3: Hermes CLI
```bash
hermes plugins install https://github.com/Eltaweeel/hermes-accounts-limits.git
hermes plugins enable accounts-limits
```

### After Installing
1. On your Hermes gateway host, ensure the plugin is enabled (`hermes plugins enable accounts-limits`) and restart your Hermes dashboard/gateway service so runtime hooks load.
2. In **Hermes Desktop**, press **Ctrl+K → Reload desktop plugins** and enable **Accounts & Limits** under **Settings → Plugins**.

## Connecting to Multiple Gateways & Reverse Proxies
- Install the full plugin on each Hermes gateway/server where you want live usage limits, configurable weighted pooling, 90-day analytics, and per-chat pinning.
- Install the Desktop UI once on your workstation (`--desktop-only` / `-DesktopOnly`).
- **TLS-terminating reverse proxies:** Write requests validate the browser `Origin` against `request.base_url` and Hermes's configured public URL (`resolve_public_url` / `HERMES_PUBLIC_URL`). If your gateway sits behind an HTTPS reverse proxy forwarding plain HTTP internally, configure Hermes's public URL so same-origin writes are recognized.

## Companion Skill & CLI Usage
Running `install.sh` or `Install-Windows.ps1` also installs the `accounts-limits` skill into `$HERMES_HOME/skills/accounts-limits/`. You can ask Hermes directly in chat (*"show all accounts and 90-day usage on this machine"* or *"set Codex weighted pooling to 60/40"*) or run the CLI directly:
```bash
python3 ~/.hermes/skills/accounts-limits/scripts/accounts_usage_cli.py inventory --window 30d
python3 ~/.hermes/skills/accounts-limits/scripts/accounts_usage_cli.py analytics --window 90d
python3 ~/.hermes/skills/accounts-limits/scripts/accounts_usage_cli.py limits --refresh
python3 ~/.hermes/skills/accounts-limits/scripts/accounts_usage_cli.py pool-ratio --provider openai-codex --set 60/40
```

## Upgrade & Uninstall

### Upgrade
Pull the latest release (or extract the new ZIP) and re-run `bash install.sh` or `.\Install-Windows.ps1`, then restart your Hermes gateway and reload desktop plugins.

### Uninstall
1. Disable the plugin: `hermes plugins disable accounts-limits` (and toggle off in Hermes Desktop Settings → Plugins).
2. Remove the installed directories:
   - `$HERMES_HOME/plugins/accounts-limits`
   - `$HERMES_HOME/desktop-plugins/accounts-limits`
   - `$HERMES_HOME/skills/accounts-limits`
3. *(Optional)* Remove plugin state files under `$HERMES_HOME/account-controls/` (your `auth.json` and `config.yaml` remain intact).
4. Restart your Hermes gateway and reload desktop plugins.

## Files Written by This Plugin
All runtime state lives inside `$HERMES_HOME` (never inside the plugin directory):
- `$HERMES_HOME/account-controls/session-bindings.json` — per-chat account pins (keyed by stable credential row ID) and failover runtime badges
- `$HERMES_HOME/account-controls/pool-config.json` — per-provider weighted pooling ratios (default `70/30`, configurable `5–95%` primary/secondary)
- `$HERMES_HOME/account-controls/pool-state.json` — weighted rotation step and 5-hour clock-priming timestamps
- `$HERMES_HOME/account-controls/codex-mode.json` — active Codex routing mode metadata and primary row ID
- `$HERMES_HOME/account-controls/usage-analytics-config.json` — analytics retention days, enabled local sources, custom model pricing, model aliases, and include/exclude filters
- `$HERMES_HOME/account-controls/usage-analytics-cache.json` — incremental mtime/size local usage rollup cache for fast `24h`/`7d`/`30d`/`90d` queries
- `$HERMES_HOME/account-controls/runtime-hooks.json` — process-level runtime hook health, seam, and plugin version
- `$HERMES_HOME/account-controls/antigravity/{mode.json,accounts/,backups/}` — Antigravity slot metadata and rolling token backups (last 10 kept)
- `$HERMES_HOME/accounts-limits.pending.json` — temporary metadata-only recovery journal during a two-file Codex routing change (deleted automatically on success; recoverable via `POST /recover`)
- `$HERMES_HOME/config.yaml` & `$HERMES_HOME/auth.json` — updated only when you explicitly change Codex routing mode (only `credential_pool_strategies.openai-codex` and Codex row `priority` fields are touched)

## Limitations & Compatibility
- **Core hook seam:** Per-chat pinning, duplicate-principal deduplication, and configurable weighted clock-priming hook into Hermes's credential pool selection internals (`_strategy_pick` / `_record_pick`, with fallback to `_select_unlocked`). If a future Hermes release changes these internals, the plugin degrades safely to native routing and surfaces hook status in the UI.
- **Per-provider pinning:** OpenAI Codex pinning works out of the box via the plugin's gateway hooks. Antigravity and Claude pinning are enabled only when a compatible provider consumer is detected on the gateway; otherwise those providers are surfaced as read-only and reject pin writes with HTTP 422.

## Privacy & Security
Account labels from your local `auth.json` and Claude subscription metadata (if linked) are displayed only in your own authenticated Hermes Desktop UI. No OAuth tokens, refresh tokens, or API keys are ever returned by the API or written to logs. See [SECURITY.md](SECURITY.md) for details.

## License
Released under the [MIT License](LICENSE).
