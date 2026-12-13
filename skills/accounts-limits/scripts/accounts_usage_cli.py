#!/usr/bin/env python3
"""Accounts & Limits v5.0 CLI — portable machine account inventory, live limits, 90-day analytics & pool ratio control.

Zero secrets are ever printed. Works on any Linux/macOS/Windows machine with Python 3.10+.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any


def _resolve_hermes_home(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_home = os.environ.get('HERMES_HOME', '').strip()
    if env_home:
        return Path(env_home).expanduser().resolve()
    return (Path.home() / '.hermes').resolve()


def _find_dashboard_dir(hermes_home: Path, plugin_dir: str | None) -> Path:
    candidates: list[Path] = []
    if plugin_dir:
        candidates.append(Path(plugin_dir).expanduser().resolve() / 'dashboard')
        candidates.append(Path(plugin_dir).expanduser().resolve())
    candidates.append(hermes_home / 'plugins' / 'accounts-limits' / 'dashboard')
    here = Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / 'dashboard'
        if (cand / 'usage_analytics.py').is_file() and (cand / 'account_controls_runtime.py').is_file():
            candidates.append(cand)
            break
    for cand in candidates:
        if (cand / 'usage_analytics.py').is_file() and (cand / 'account_controls_runtime.py').is_file():
            return cand
    raise FileNotFoundError(
        'Could not locate accounts-limits dashboard modules. '
        'Install the accounts-limits plugin first (./install.sh or Install-Windows.ps1) or pass --plugin-dir.'
    )


def _load_module(name: str, path: Path):
    existing = sys.modules.get(name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f'Unable to load module {name} from {path}')
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _ensure_hermes_agent_on_path(hermes_home: Path) -> None:
    candidates = [
        hermes_home / 'hermes-agent',
        Path.home() / '.hermes' / 'hermes-agent',
    ]
    for cand in candidates:
        if (cand / 'agent').is_dir() and str(cand) not in sys.path:
            sys.path.insert(0, str(cand))


def _load_modules(hermes_home: Path, plugin_dir: str | None):
    _ensure_hermes_agent_on_path(hermes_home)
    dash = _find_dashboard_dir(hermes_home, plugin_dir)
    rt = _load_module('accounts_limits._runtime', dash / 'account_controls_runtime.py')
    sys.modules.setdefault('account_controls_runtime', rt)
    ua = _load_module('accounts_limits._usage_analytics', dash / 'usage_analytics.py')
    api = None
    if (dash / 'plugin_api.py').is_file():
        try:
            api = _load_module('accounts_limits._plugin_api', dash / 'plugin_api.py')
        except Exception:
            api = None
    return rt, ua, api


def _fmt_usd(val: Any) -> str:
    try:
        n = float(val or 0.0)
    except Exception:
        return '$0.00'
    if n == 0:
        return '$0.00'
    if n < 0.01:
        return f'${n:.4f}'
    return f'${n:,.2f}'


def _fmt_tokens(val: Any) -> str:
    try:
        n = float(val or 0)
    except Exception:
        return '0'
    if n >= 1e9:
        return f'{n / 1e9:.2f}B'
    if n >= 1e6:
        return f'{n / 1e6:.2f}M'
    if n >= 1e3:
        return f'{n / 1e3:.1f}K'
    return str(int(round(n)))


def _fmt_pct(rate: Any) -> str:
    if rate is None:
        return '-'
    try:
        val = float(rate)
        return f'{val:.1f}%'
    except Exception:
        return '-'


def _emit(payload: dict[str, Any], as_json: bool, text_lines: list[str]) -> int:
    if as_json:
        print(json.dumps(payload, indent=2))
    else:
        print('\n'.join(text_lines))
    return 0


def cmd_inventory(args: argparse.Namespace) -> int:
    home = _resolve_hermes_home(args.hermes_home)
    user_home = Path(args.user_home).expanduser().resolve() if args.user_home else Path.home()
    rt, ua, api = _load_modules(home, args.plugin_dir)
    if api is not None:
        controller = api.AccountController(home=home, default_claude_dir=user_home / '.claude')
        catalog = controller.accounts_catalog()
        providers = catalog.get('providers', [])
    else:
        providers = rt.discover_all_providers(home, default_claude_dir=user_home / '.claude')
    pool_cfg = rt.read_pool_config(home)
    analytics = ua.build_usage_summary(
        home,
        user_home=user_home,
        window=args.window,
        start_date=args.start_date,
        end_date=args.end_date,
        tz=args.tz,
        refresh=args.refresh,
    )
    tot = analytics['totals']
    usage_status = tot.get('usage_status', 'complete')
    payload = {
        'plugin_version': rt.PLUGIN_VERSION,
        'hermes_home': str(home),
        'pool_config': pool_cfg,
        'providers': providers,
        'analytics': {
            'window': analytics['window'],
            'start_date': analytics.get('start_date'),
            'end_date': analytics.get('end_date'),
            'days_in_range': analytics.get('days_in_range'),
            'time_zone': analytics['time_zone'],
            'usage_status': usage_status,
            'totals': tot,
            'by_source': analytics['by_source'],
            'top_models': analytics['by_model'][:10],
            'unpriced_models': analytics['unpriced_models'],
            'retention_days': analytics['retention_days'],
            'retention_clipped': analytics.get('retention_clipped', False),
        },
    }
    lines = [
        f'Accounts & Limits v{rt.PLUGIN_VERSION} — Machine Inventory',
        f'Hermes Home: {home}',
        '',
        '=== Linked Subscription & Auth Providers ===',
    ]
    if not providers:
        lines.append('  (no providers detected in auth.json or subscription slots)')
    for prov in providers:
        ratio = prov.get('pool_ratio')
        ratio_str = f' | ratio {ratio[0]}/{ratio[1]}' if isinstance(ratio, list) and len(ratio) == 2 else ''
        mode_str = prov.get('mode') or 'default'
        lines.append(f"- {prov.get('label') or prov.get('provider')} [{mode_str}{ratio_str}]")
        for acct in prov.get('accounts', []):
            st = acct.get('status')
            st_str = f' (status={st})' if st else ''
            lines.append(f"    * {acct.get('key')}: {acct.get('label')}{st_str}")
    lines += [
        '',
        f"=== Local Usage Analytics ({analytics['window']}, tz={analytics['time_zone']}) ===",
        f"  Cost (API-equiv): {_fmt_usd(tot['cost_usd'])} ({usage_status}) | Tokens: {_fmt_tokens(tot['total_tokens'])} | Cache Hit: {_fmt_pct(tot['cache_hit_rate'])} | Turns: {tot['turns']:,}",
    ]
    for src in analytics['by_source']:
        fcount = src.get('files_scanned', 0)
        state = f'{fcount} file(s)' if src['turns'] > 0 else ('detected' if src['installed'] else 'not found')
        lines.append(
            f"  - {src['label']}: {_fmt_usd(src['cost_usd'])} | {_fmt_tokens(src['total_tokens'])} tokens | {src['turns']:,} turns ({state})"
        )
    if analytics['unpriced_models']:
        lines.append('  Unpriced models: ' + ', '.join(analytics['unpriced_models']))
    return _emit(payload, args.json, lines)


def cmd_analytics(args: argparse.Namespace) -> int:
    home = _resolve_hermes_home(args.hermes_home)
    user_home = Path(args.user_home).expanduser().resolve() if args.user_home else Path.home()
    _, ua, _ = _load_modules(home, args.plugin_dir)
    summary = ua.build_usage_summary(
        home,
        user_home=user_home,
        window=args.window,
        start_date=args.start_date,
        end_date=args.end_date,
        tz=args.tz,
        source_filter=args.source,
        provider_filter=getattr(args, 'provider', None),
        refresh=args.refresh,
    )
    tot = summary['totals']
    usage_status = tot.get('usage_status', 'complete')
    range_tag = f" {summary['start_date']}..{summary['end_date']}" if summary.get('start_date') and summary.get('end_date') else ''
    lines = [
        f"Usage Analytics ({summary['window']}{range_tag}, tz={summary['time_zone']}, retention={summary['retention_days']})",
        f"  API-Equivalent Cost : {_fmt_usd(tot['cost_usd'])} ({usage_status})",
        f"  Total Tokens        : {_fmt_tokens(tot['total_tokens'])} (in={_fmt_tokens(tot['input_tokens'])}, out={_fmt_tokens(tot['output_tokens'])})",
        f"  Prompt Cache        : hit={_fmt_pct(tot['cache_hit_rate'])} (read={_fmt_tokens(tot['cached_input_tokens'])}, write={_fmt_tokens(tot['cache_creation_tokens'])})",
        f"  Turns               : {tot['turns']:,}",
    ]
    if summary.get('by_provider'):
        lines += ['', 'By Hermes Provider / Plugin:']
        for prov in summary['by_provider']:
            tag = 'installed' if prov.get('installed') else 'historical'
            lines.append(
                f"  - {prov['label']:34s} {_fmt_usd(prov['cost_usd']):>10s}  {_fmt_tokens(prov['total_tokens']):>8s} tok  cache {_fmt_pct(prov['cache_hit_rate']):>6s}  ({prov['turns']:,} turns, {tag})"
            )
    lines += ['', 'By Source:']
    for src in summary['by_source']:
        lines.append(
            f"  - {src['label']:16s} {_fmt_usd(src['cost_usd']):>10s}  {_fmt_tokens(src['total_tokens']):>8s} tok  cache {_fmt_pct(src['cache_hit_rate']):>6s}  ({src['turns']:,} turns, {src.get('files_scanned', 0)} files)"
        )
    lines += ['', 'Top Models:']
    for row in summary['by_model'][: args.top]:
        cost_txt = 'unpriced' if row.get('pricing_source') == 'unpriced' else _fmt_usd(row['cost_usd'])
        lines.append(
            f"  - {row['model']:34s} {cost_txt:>10s}  {_fmt_tokens(row['total_tokens']):>8s} tok  cache {_fmt_pct(row['cache_hit_rate']):>6s}  ({row['turns']:,} turns)"
        )
    if summary['unpriced_models']:
        lines += ['', 'Unpriced models: ' + ', '.join(summary['unpriced_models'])]
    return _emit(summary, args.json, lines)


def cmd_limits(args: argparse.Namespace) -> int:
    home = _resolve_hermes_home(args.hermes_home)
    user_home = Path(args.user_home).expanduser().resolve() if args.user_home else Path.home()
    _, _, api = _load_modules(home, args.plugin_dir)
    if api is None:
        raise RuntimeError('plugin_api.py could not be imported (install Hermes dependencies to query live limits).')
    controller = api.AccountController(home=home, default_claude_dir=user_home / '.claude')
    usage = controller.usage(refresh=bool(args.refresh))
    lines = [f"Live Subscription Limits (fetched_at={usage.get('fetched_at')})"]
    for acct in usage.get('accounts', []):
        if not acct.get('available'):
            lines.append(f"- {acct.get('label') or acct.get('key')}: unavailable ({acct.get('unavailable_reason')})")
            continue
        plan = f" [{acct['plan']}]" if acct.get('plan') else ''
        lines.append(f"- {acct.get('label') or acct.get('key')}{plan}:")
        for win in acct.get('windows', []):
            used = win.get('used_percent')
            rem = win.get('remaining_percent')
            left = rem if rem is not None else (100 - used if used is not None else None)
            left_txt = f'{round(left)}% left' if left is not None else 'unknown'
            lines.append(f"    * {win.get('label')}: {left_txt} (resets {win.get('resets_at') or 'unknown'})")
    return _emit(usage, args.json, lines)


def cmd_pool_ratio(args: argparse.Namespace) -> int:
    home = _resolve_hermes_home(args.hermes_home)
    rt, _, _ = _load_modules(home, args.plugin_dir)
    alias_map = {
        'codex': 'openai-codex',
        'openai-codex': 'openai-codex',
        'antigravity': 'antigravity-subscription-directsdk',
        'antigravity-subscription-directsdk': 'antigravity-subscription-directsdk',
        'all': 'all',
    }
    if args.set:
        prov = alias_map.get((args.provider or 'openai-codex').strip().lower())
        if not prov:
            raise ValueError(f'Unsupported provider: {args.provider}')
        norm = rt.normalize_pool_ratio(args.set)
        targets = ['openai-codex', 'antigravity-subscription-directsdk'] if prov == 'all' else [prov]
        for target in targets:
            rt.write_pool_ratio(home, target, norm)
    cfg = rt.read_pool_config(home)
    lines = ['Weighted Pool Ratios (primary/secondary, presets: 50/50, 60/40, 70/30, 80/20, 90/10 or custom 5-95%):']
    for prov, ratio in cfg['ratios'].items():
        lines.append(f'  - {prov}: {ratio[0]}/{ratio[1]}')
    return _emit(cfg, args.json, lines)


def cmd_analytics_config(args: argparse.Namespace) -> int:
    home = _resolve_hermes_home(args.hermes_home)
    _, ua, _ = _load_modules(home, args.plugin_dir)
    cfg = ua.read_analytics_config(home)
    patch_doc: dict[str, Any] = {}
    if args.retention is not None:
        patch_doc['retention_days'] = 'unlimited' if str(args.retention).lower() == 'unlimited' else int(args.retention)
    if args.alias or args.remove_alias:
        aliases = dict(cfg.get('model_aliases') or {})
        for item in args.alias or []:
            if '=' not in item:
                raise ValueError(f'Invalid --alias {item!r}; use FROM=TO')
            src, dst = item.split('=', 1)
            aliases[src.strip()] = dst.strip()
        for key in args.remove_alias or []:
            aliases.pop(key.strip(), None)
        patch_doc['model_aliases'] = aliases
    if args.price or args.remove_price:
        pricing = dict(cfg.get('custom_pricing') or {})
        for item in args.price or []:
            if '=' not in item:
                raise ValueError(f'Invalid --price {item!r}; use MODEL=IN,CREAD,CWRITE,OUT')
            model, vals = item.split('=', 1)
            parts = [float(x.strip()) for x in vals.split(',')]
            if len(parts) != 4:
                raise ValueError(f'Invalid --price {item!r}; expected 4 comma-separated numbers (IN,CREAD,CWRITE,OUT)')
            pricing[model.strip()] = {
                'input_per_m': parts[0],
                'cached_input_per_m': parts[1],
                'cache_write_per_m': parts[2],
                'output_per_m': parts[3],
            }
        for key in args.remove_price or []:
            pricing.pop(key.strip(), None)
        patch_doc['custom_pricing'] = pricing
    if args.enable_source or args.disable_source:
        sources = dict(cfg.get('enabled_sources') or {})
        for src in args.enable_source or []:
            sources[src.strip()] = True
        for src in args.disable_source or []:
            sources[src.strip()] = False
        patch_doc['enabled_sources'] = sources
    if patch_doc:
        cfg = ua.write_analytics_config(home, patch_doc)
    lines = [
        f"Retention: {cfg['retention_days']}",
        'Enabled sources: ' + ', '.join(k for k, v in cfg['enabled_sources'].items() if v),
        f"Model filter: {cfg['model_filter']['mode']} ({len(cfg['model_filter']['models'])} models)",
        f"Aliases: {len(cfg['model_aliases'])} | Custom pricing entries: {len(cfg['custom_pricing'])}",
    ]
    return _emit(cfg, args.json, lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description='Accounts & Limits v5.0 CLI')
    p.add_argument('--hermes-home', default=None, help='Override HERMES_HOME (default: $HERMES_HOME or ~/.hermes)')
    p.add_argument('--user-home', default=None, help='Override user home directory for local CLI log discovery')
    p.add_argument('--plugin-dir', default=None, help='Path to accounts-limits plugin directory')
    p.add_argument('--json', action='store_true', help='Output structured JSON')
    sub = p.add_subparsers(dest='cmd', required=True)

    inv = sub.add_parser('inventory', help='Discover all subscriptions, accounts, pool ratios, and usage on this machine')
    inv.add_argument('--window', default='30d', choices=['24h', '7d', '30d', '90d', 'ytd', 'custom'])
    inv.add_argument('--start-date', default=None, help='Start date YYYY-MM-DD (required when --window custom)')
    inv.add_argument('--end-date', default=None, help='End date YYYY-MM-DD (required when --window custom)')
    inv.add_argument('--tz', default=None, help='IANA timezone (e.g. UTC, America/New_York, Africa/Cairo)')
    inv.add_argument('--refresh', action='store_true', help='Force full rescan of local logs')
    inv.set_defaults(func=cmd_inventory)

    an = sub.add_parser('analytics', help='API-equivalent cost, token, and cache analytics (24h/7d/30d/90d/ytd/custom)')
    an.add_argument('--window', default='30d', choices=['24h', '7d', '30d', '90d', 'ytd', 'custom'])
    an.add_argument('--start-date', default=None, help='Start date YYYY-MM-DD (required when --window custom)')
    an.add_argument('--end-date', default=None, help='End date YYYY-MM-DD (required when --window custom)')
    an.add_argument('--tz', default=None)
    an.add_argument('--source', default=None, help='Filter to one source (hermes, codex, claude, opencode, pi, grok, antigravity)')
    an.add_argument('--provider', default=None, help='Filter to one Hermes provider/plugin slug (e.g. openai-codex, claude-subscription-directsdk-experimental, antigravity-subscription-directsdk)')
    an.add_argument('--top', type=int, default=15, help='Max models to print in text mode')
    an.add_argument('--refresh', action='store_true')
    an.set_defaults(func=cmd_analytics)

    lim = sub.add_parser('limits', help='Fetch live 5-hour and weekly subscription limits')
    lim.add_argument('--refresh', action='store_true', help='Bypass 30s read cache')
    lim.set_defaults(func=cmd_limits)

    pr = sub.add_parser('pool-ratio', help='Show or set weighted pooling ratio (primary/secondary)')
    pr.add_argument('--provider', default='openai-codex', help='openai-codex, antigravity, or all')
    pr.add_argument('--set', default=None, help='New ratio e.g. 50/50, 60/40, 70/30, 80/20, 90/10, or custom 5-95')
    pr.set_defaults(func=cmd_pool_ratio)

    ac = sub.add_parser('analytics-config', help='View or update analytics retention, aliases, pricing, and sources')
    ac.add_argument('--retention', default=None, help='30, 60, 90, 92, 180, 365, or unlimited')
    ac.add_argument('--alias', action='append', help='Add model alias FROM=TO')
    ac.add_argument('--remove-alias', action='append', help='Remove model alias FROM')
    ac.add_argument('--price', action='append', help='Custom USD/1M rate MODEL=IN,CREAD,CWRITE,OUT')
    ac.add_argument('--remove-price', action='append', help='Remove custom price for MODEL')
    ac.add_argument('--enable-source', action='append')
    ac.add_argument('--disable-source', action='append')
    ac.set_defaults(func=cmd_analytics_config)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
