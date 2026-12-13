---
name: accounts-limits
description: Use when checking machine accounts, limits, 90d cost/tokens, or pool ratios.
---

# Accounts & Limits Operator Skill

Discover active AI subscriptions and accounts on the current machine, inspect live 5-hour/weekly quota limits, run `24h`/`7d`/`30d`/`90d`/`ytd`/`custom` cost & token analytics across local tools, and configure weighted pooling splits without touching or printing raw credentials.

## When to Use
- User asks what AI subscriptions, profiles, or accounts are configured on this machine or VPS.
- User asks for live 5-hour / weekly quota limits or reset times across Codex, Antigravity, or Claude.
- User asks for 24h, 7d, 30d, or 90d cost, token volume, prompt cache hit rate, or per-model / per-tool usage breakdown.
- User wants to change weighted pooling ratios (for example `50/50`, `60/40`, `70/30`, `80/20`, `90/10`, or any custom `5–95%` primary/secondary split).
- User wants to add custom model pricing, alias mappings (`Map to`), model include/exclude filters, or change local analytics cache retention.

## Safety Rules
- Never read, print, or paste raw tokens, cookies, API keys, or `auth.json` secrets.
- Always use the bundled helper script `scripts/accounts_usage_cli.py` (or the Accounts & Limits dashboard API) which returns sanitized metadata only.
- When changing weighted pooling ratios, confirm the target provider (`openai-codex`, `antigravity`, or `all`) and report the updated split.

## Quick Commands

Run the bundled helper script from this skill directory (replace `<SKILL_DIR>` with the installed skill path, typically `~/.hermes/skills/accounts-limits`):

```bash
# 1. Full machine inventory (linked subscriptions, pool ratios, + 30d usage across all local tools)
python3 <SKILL_DIR>/scripts/accounts_usage_cli.py inventory --window 30d

# 2. Cost, token, cache hit rate & model breakdown (windows: 24h, 7d, 30d, 90d, ytd, custom)
python3 <SKILL_DIR>/scripts/accounts_usage_cli.py analytics --window 90d
python3 <SKILL_DIR>/scripts/accounts_usage_cli.py analytics --window ytd
python3 <SKILL_DIR>/scripts/accounts_usage_cli.py analytics --window custom --start-date 2026-10-01 --end-date 2026-12-13

# Filter analytics to one local tool (hermes, codex, claude, opencode, pi, grok, antigravity)
python3 <SKILL_DIR>/scripts/accounts_usage_cli.py analytics --window 30d --source codex

# 3. Live 5-hour & weekly quota limits (add --refresh to bypass 30s cache)
python3 <SKILL_DIR>/scripts/accounts_usage_cli.py limits --refresh

# 4. View or update weighted pooling ratio (presets: 50/50, 60/40, 70/30, 80/20, 90/10, or any 5-95% split)
python3 <SKILL_DIR>/scripts/accounts_usage_cli.py pool-ratio
python3 <SKILL_DIR>/scripts/accounts_usage_cli.py pool-ratio --provider openai-codex --set 60/40
python3 <SKILL_DIR>/scripts/accounts_usage_cli.py pool-ratio --provider all --set 50/50

# 5. Customize analytics retention, model aliases, or USD/1M pricing
python3 <SKILL_DIR>/scripts/accounts_usage_cli.py analytics-config --retention 92
python3 <SKILL_DIR>/scripts/accounts_usage_cli.py analytics-config --alias custom-model=gpt-5.4
python3 <SKILL_DIR>/scripts/accounts_usage_cli.py analytics-config --price custom-model=2.5,0.25,2.5,15.0
```

Add `--json` to any command when you need structured output to summarize or post-process.

## Codex identity

In the full edition use the returned slot key and label, never the row's position in the pool. ID-backed pins follow the account. Check CLI resolver metadata and relay result (`accountSlot`, `accountLabel`, `failoverReason`) separately from subscription meters. The Market edition does not access CLI identities; its provider snapshot does not attribute usage to individual jobs.

## Reporting Checklist
When answering the user:
1. Lead with active subscriptions/accounts discovered on the machine and their current routing mode + weighted split (e.g., `60/40 A→B`).
2. For limits, show remaining % and reset countdowns in the user's timezone.
3. For analytics, show window (`24h`/`7d`/`30d`/`90d`), API-equivalent USD cost, total tokens, prompt cache hit rate, per-source breakdown, and note any unpriced models if present (offering to price or alias them).
