"""Comprehensive v5.1.0 backend tests: configurable weighted pooling, 90-day analytics & companion CLI."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
DASH = ROOT / 'dashboard'
CLI_PATH = ROOT / 'skills' / 'accounts-limits' / 'scripts' / 'accounts_usage_cli.py'


def _load_mod(name: str, path: Path):
    existing = sys.modules.get(name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


RT = _load_mod('accounts_limits._runtime', DASH / 'account_controls_runtime.py')
sys.modules.setdefault('account_controls_runtime', RT)
UA = _load_mod('accounts_limits._usage_analytics', DASH / 'usage_analytics.py')
API = _load_mod('accounts_limits._plugin_api_v5_test', DASH / 'plugin_api.py')


def _seed_hermes_home(tmp: Path) -> None:
    (tmp / 'config.yaml').write_text(
        'credential_pool_strategies:\n  openai-codex: round_robin\n',
        encoding='utf-8',
    )
    auth = {
        'credential_pool': {
            'openai-codex': [
                {
                    'id': 'row_a_001',
                    'label': 'Account Alpha',
                    'priority': 1,
                    'access_token': 'tok-a',
                    'account_id': 'acct-alpha',
                    'last_status': 'ok',
                },
                {
                    'id': 'row_b_002',
                    'label': 'Account Beta',
                    'priority': 2,
                    'access_token': 'tok-b',
                    'account_id': 'acct-beta',
                    'last_status': 'ok',
                },
            ]
        }
    }
    (tmp / 'auth.json').write_text(json.dumps(auth), encoding='utf-8')


def _seed_usage_sources(hermes_home: Path, user_home: Path) -> None:
    now = datetime.now(timezone.utc)
    t_recent = (now - timedelta(hours=2)).replace(minute=15, second=0, microsecond=0)
    t_mid = (now - timedelta(days=5)).replace(hour=10, minute=0, second=0, microsecond=0)
    t_old = (now - timedelta(days=45)).replace(hour=14, minute=0, second=0, microsecond=0)

    # 1. Hermes state.db
    db_path = hermes_home / 'state.db'
    conn = sqlite3.connect(db_path)
    conn.execute(
        '''CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            model TEXT,
            started_at REAL,
            ended_at REAL,
            input_tokens INTEGER,
            output_tokens INTEGER,
            cache_read_tokens INTEGER,
            cache_write_tokens INTEGER,
            reasoning_tokens INTEGER,
            estimated_cost_usd REAL
        )'''
    )
    conn.execute(
        '''CREATE TABLE session_model_usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT,
            model TEXT,
            first_seen REAL,
            last_seen REAL,
            input_tokens INTEGER,
            output_tokens INTEGER,
            cache_read_tokens INTEGER,
            cache_write_tokens INTEGER,
            reasoning_tokens INTEGER,
            estimated_cost_usd REAL,
            call_count INTEGER
        )'''
    )
    conn.execute(
        'INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?)',
        ('s1', 'gpt-5.4', t_recent.timestamp(), t_recent.timestamp() + 60, 100_000, 20_000, 400_000, 0, 5_000, 0.0),
    )
    conn.execute(
        'INSERT INTO session_model_usage (session_id, model, first_seen, last_seen, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens, estimated_cost_usd, call_count) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
        ('s1', 'gpt-5.4', t_recent.timestamp(), t_recent.timestamp() + 30, 100_000, 20_000, 400_000, 0, 5_000, 0.0, 2),
    )
    conn.execute(
        'INSERT INTO session_model_usage (session_id, model, first_seen, last_seen, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens, estimated_cost_usd, call_count) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
        ('s2', 'my-custom-mystery-model', t_old.timestamp(), t_old.timestamp() + 10, 50_000, 10_000, 0, 0, 0, 0.0, 1),
    )
    conn.commit()
    conn.close()

    # 2. Codex CLI JSONL
    codex_dir = user_home / '.codex' / 'sessions' / '2026' / '12'
    codex_dir.mkdir(parents=True, exist_ok=True)
    codex_lines = [
        json.dumps({'timestamp': t_mid.isoformat(), 'type': 'turn_context', 'payload': {'model': 'gpt-5.4'}}),
        json.dumps({
            'timestamp': t_mid.isoformat(),
            'type': 'event_msg',
            'payload': {
                'type': 'token_count',
                'info': {
                    'last_token_usage': {
                        'input_tokens': 250_000,
                        'cached_input_tokens': 200_000,
                        'output_tokens': 15_000,
                        'reasoning_output_tokens': 2_000,
                    }
                },
            },
        }),
    ]
    (codex_dir / 'rollout-1.jsonl').write_text('\n'.join(codex_lines) + '\n', encoding='utf-8')

    # 3. Claude Code JSONL
    claude_dir = user_home / '.claude' / 'projects' / 'proj-a'
    claude_dir.mkdir(parents=True, exist_ok=True)
    claude_lines = [
        json.dumps({
            'timestamp': t_recent.isoformat(),
            'type': 'assistant',
            'message': {
                'id': 'msg_01',
                'model': 'claude-sonnet-4-5',
                'usage': {
                    'input_tokens': 10_000,
                    'cache_read_input_tokens': 90_000,
                    'cache_creation_input_tokens': 20_000,
                    'output_tokens': 5_000,
                },
            },
        })
    ]
    (claude_dir / 'session-1.jsonl').write_text('\n'.join(claude_lines) + '\n', encoding='utf-8')


class ConfigurablePoolRatioTests(unittest.TestCase):
    def test_normalize_and_schedule_ratios(self):
        self.assertEqual(RT.normalize_pool_ratio('50/50'), (50, 50))
        self.assertEqual(RT.normalize_pool_ratio('60-40'), (60, 40))
        self.assertEqual(RT.normalize_pool_ratio([80, 20]), (80, 20))
        self.assertEqual(RT.normalize_pool_ratio({'primary_pct': 55}), (55, 45))
        self.assertEqual(RT.normalize_pool_ratio(65), (65, 35))
        for bad in ('0/100', '100/0', '96/4', '4/96', '60/50', 'abc', True):
            with self.assertRaises(ValueError):
                RT.normalize_pool_ratio(bad)

        for p, s in ((50, 50), (60, 40), (70, 30), (80, 20), (90, 10), (55, 45)):
            sched = RT.build_weighted_schedule(p, s)
            self.assertGreater(len(sched), 0)
            self.assertEqual(sched.count(0) * 100, len(sched) * p)
            self.assertEqual(sched.count(1) * 100, len(sched) * s)
            # First slot is primary
            self.assertEqual(sched[0], 0)

    def test_weighted_pool_honors_custom_50_50_and_60_40(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            RT.write_pool_ratio(home, 'openai-codex', (50, 50))
            self.assertEqual(RT.read_pool_ratio(home, 'openai-codex'), (50, 50))

            # Prime both accounts first (2 priming turns), then measure 20 turns
            now = time.time()
            p1, r1 = RT.select_weighted_pool_slot(home, 'openai-codex', ['A', 'B'], 'A', now=now)
            p2, r2 = RT.select_weighted_pool_slot(home, 'openai-codex', ['A', 'B'], 'A', now=now + 1)
            self.assertEqual((p1, p2), ('A', 'B'))
            self.assertEqual((r1, r2), ('clock_prime', 'clock_prime'))

            picks_50 = [
                RT.select_weighted_pool_slot(home, 'openai-codex', ['A', 'B'], 'A', now=now + 10 + i)
                for i in range(20)
            ]
            self.assertEqual([p for p, _ in picks_50].count('A'), 10)
            self.assertEqual([p for p, _ in picks_50].count('B'), 10)
            self.assertTrue(all(r == 'weighted_50_50' for _, r in picks_50))

            # Switch to 60/40 and measure 100 turns
            RT.write_pool_ratio(home, 'openai-codex', (60, 40))
            picks_60 = [
                RT.select_weighted_pool_slot(home, 'openai-codex', ['A', 'B'], 'A', now=now + 100 + i)
                for i in range(100)
            ]
            self.assertEqual([p for p, _ in picks_60].count('A'), 60)
            self.assertEqual([p for p, _ in picks_60].count('B'), 40)
            self.assertTrue(all(r == 'weighted_60_40' for _, r in picks_60))

            # 100% auto-failover when primary A is exhausted
            fo, fo_reason = RT.select_weighted_pool_slot(home, 'openai-codex', ['B'], 'A', now=now + 300)
            self.assertEqual(fo, 'B')
            self.assertEqual(fo_reason, 'failover_sole')

    def test_pool_ratio_http_endpoints(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            _seed_hermes_home(home)
            ctrl = API.AccountController(home=home)
            app = FastAPI()
            app.include_router(API.create_router(ctrl))
            client = TestClient(app)
            headers = {'origin': 'http://testserver'}

            r = client.post('/pool/ratio', json={'provider': 'openai-codex', 'ratio': '60/40'}, headers=headers)
            self.assertEqual(r.status_code, 200, r.text)
            body = r.json()
            self.assertEqual(body['pool_config']['ratios']['openai-codex'], [60, 40])

            st = client.get('/status').json()
            self.assertEqual(st['plugin_version'], '5.1.0')
            self.assertEqual(st['pool_ratio'], [60, 40])

            # Mode update can also supply pool_ratio
            r2 = client.post(
                '/mode',
                json={'mode': 'pool_ab', 'revision': st['revision'], 'pool_ratio': '50/50'},
                headers=headers,
            )
            self.assertEqual(r2.status_code, 200, r2.text)
            self.assertEqual(r2.json()['pool_ratio'], [50, 50])

            # Invalid ratio rejected with 422
            bad = client.post('/pool/ratio', json={'provider': 'openai-codex', 'primary_pct': 99}, headers=headers)
            self.assertEqual(bad.status_code, 422)


class UsageAnalyticsTests(unittest.TestCase):
    def test_multi_source_windows_pricing_aliases_and_filters(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            hermes_home = root / '.hermes'
            user_home = root / 'user'
            hermes_home.mkdir()
            user_home.mkdir()
            _seed_hermes_home(hermes_home)
            _seed_usage_sources(hermes_home, user_home)

            # 90d includes all 3 sources + mystery unpriced model
            s90 = UA.build_usage_summary(hermes_home, user_home=user_home, window='90d', tz='UTC')
            self.assertEqual(s90['window'], '90d')
            self.assertEqual(len(s90['buckets']), 90)
            self.assertGreater(s90['totals']['cost_usd'], 0.0)
            self.assertEqual(s90['totals']['usage_status'], 'partial')
            self.assertIn('my-custom-mystery-model', s90['unpriced_models'])
            self.assertIsNotNone(s90['totals']['cache_hit_rate'])
            self.assertGreater(s90['totals']['cache_hit_rate'], 50.0)

            # 24h returns 24 hourly buckets and excludes the 45-day-old mystery model
            s24 = UA.build_usage_summary(hermes_home, user_home=user_home, window='24h', tz='Africa/Cairo')
            self.assertEqual(len(s24['buckets']), 24)
            self.assertEqual(s24['time_zone'], 'Africa/Cairo')
            self.assertEqual(s24['unpriced_models'], [])
            self.assertEqual(s24['totals']['usage_status'], 'complete')

            # Source filter isolates Codex CLI
            sc = UA.build_usage_summary(hermes_home, user_home=user_home, window='30d', tz='UTC', source_filter='codex')
            self.assertEqual(sc['totals']['turns'], 1)

            # Alias maps mystery model -> gpt-5.4, eliminating unpriced_models
            UA.write_analytics_config(hermes_home, {'model_aliases': {'my-custom-mystery-model': 'gpt-5.4'}})
            s90_aliased = UA.build_usage_summary(hermes_home, user_home=user_home, window='90d', tz='UTC')
            self.assertEqual(s90_aliased['unpriced_models'], [])
            self.assertEqual(s90_aliased['totals']['usage_status'], 'complete')

            # Custom pricing override (accepts both *_per_m and short keys) changes USD total
            UA.write_analytics_config(
                hermes_home,
                {
                    'model_aliases': {},
                    'custom_pricing': {
                        'my-custom-mystery-model': {
                            'input_per_m': 10.0,
                            'cached_input_per_m': 1.0,
                            'cache_write_per_m': 10.0,
                            'output_per_m': 50.0,
                        }
                    },
                },
            )
            s90_custom = UA.build_usage_summary(hermes_home, user_home=user_home, window='90d', tz='UTC')
            self.assertEqual(s90_custom['unpriced_models'], [])
            mystery_row = next(r for r in s90_custom['by_model'] if r['model'] == 'my-custom-mystery-model')
            # 50k * $10/M ($0.50) + 10k * $50/M ($0.50) = $1.00
            self.assertAlmostEqual(mystery_row['cost_usd'], 1.0, places=4)
            self.assertEqual(mystery_row['pricing_source'], 'custom')

            # Exclude filter removes claude-sonnet-4-5
            UA.write_analytics_config(
                hermes_home,
                {'model_filter': {'mode': 'exclude', 'models': ['claude-sonnet-4-5']}},
            )
            s90_filtered = UA.build_usage_summary(hermes_home, user_home=user_home, window='90d', tz='UTC')
            models = {r['model'] for r in s90_filtered['by_model']}
            self.assertNotIn('claude-sonnet-4-5', models)

    def test_analytics_http_and_cli_integration(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            hermes_home = root / '.hermes'
            user_home = root / 'user'
            hermes_home.mkdir()
            user_home.mkdir()
            _seed_hermes_home(hermes_home)
            _seed_usage_sources(hermes_home, user_home)

            ctrl = API.AccountController(home=hermes_home)
            ctrl.agy.live_home = user_home
            app = FastAPI()
            app.include_router(API.create_router(ctrl))
            client = TestClient(app)
            headers = {'origin': 'http://testserver'}

            r_sum = client.get('/analytics/summary?window=90d&tz=UTC')
            self.assertEqual(r_sum.status_code, 200, r_sum.text)
            self.assertEqual(r_sum.json()['window'], '90d')
            self.assertGreater(r_sum.json()['totals']['total_tokens'], 0)

            r_cfg = client.post(
                '/analytics/config',
                json={'retention_days': 180, 'model_aliases': {'my-custom-mystery-model': 'gpt-5.4'}},
                headers=headers,
            )
            self.assertEqual(r_cfg.status_code, 200, r_cfg.text)
            self.assertEqual(r_cfg.json()['config']['retention_days'], 180)

            r_inv = client.get('/inventory?window=30d&tz=UTC')
            self.assertEqual(r_inv.status_code, 200, r_inv.text)
            self.assertIn('providers', r_inv.json())
            self.assertIn('analytics', r_inv.json())

            # Subprocess CLI verification (inventory + pool-ratio + analytics)
            cmd_base = [
                sys.executable,
                str(CLI_PATH),
                '--hermes-home', str(hermes_home),
                '--user-home', str(user_home),
                '--plugin-dir', str(ROOT),
                '--json',
            ]
            res_ratio = subprocess.run(
                cmd_base + ['pool-ratio', '--provider', 'openai-codex', '--set', '80/20'],
                capture_output=True,
                text=True,
                check=True,
            )
            ratio_doc = json.loads(res_ratio.stdout)
            self.assertEqual(ratio_doc['ratios']['openai-codex'], [80, 20])

            res_inv = subprocess.run(
                cmd_base + ['inventory', '--window', '90d', '--tz', 'UTC'],
                capture_output=True,
                text=True,
                check=True,
            )
            inv_doc = json.loads(res_inv.stdout)
            self.assertEqual(inv_doc['plugin_version'], '5.1.0')
            self.assertEqual(inv_doc['analytics']['unpriced_models'], [])
            self.assertEqual(inv_doc['pool_config']['ratios']['openai-codex'], [80, 20])

    def test_full_edition_profile_isolation_and_strict_bool(self):
        def _seed_db(path: Path, model: str, tokens: int) -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            ts = (datetime.now(timezone.utc) - timedelta(hours=1)).timestamp()
            con = sqlite3.connect(path)
            con.execute(
                '''CREATE TABLE session_model_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT, model TEXT, first_seen REAL, last_seen REAL,
                    input_tokens INTEGER, output_tokens INTEGER,
                    cache_read_tokens INTEGER, cache_write_tokens INTEGER,
                    reasoning_tokens INTEGER, estimated_cost_usd REAL, call_count INTEGER
                )'''
            )
            con.execute(
                'INSERT INTO session_model_usage (session_id, model, first_seen, last_seen, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens, estimated_cost_usd, call_count) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                ('s1', model, ts, ts + 5, tokens, 0, 0, 0, 0, 0.0, 1),
            )
            con.commit()
            con.close()

        def _make_client(home: Path, user_home: Path) -> TestClient:
            ctrl = API.AccountController(home=home)
            ctrl.agy.live_home = user_home
            app = FastAPI()
            app.include_router(API.create_router(ctrl))
            return TestClient(app)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            root_home = root / '.hermes'
            prof_a = root_home / 'profiles' / 'A'
            prof_b = root_home / 'profiles' / 'B'
            user_home = root / 'user'
            user_home.mkdir()
            for h in (root_home, prof_a, prof_b):
                h.mkdir(parents=True, exist_ok=True)
                _seed_hermes_home(h)
            _seed_db(root_home / 'state.db', 'gpt-5.4', 1000)
            _seed_db(prof_a / 'state.db', 'gpt-5.4', 2000)
            _seed_db(prof_b / 'state.db', 'gpt-5.4', 4000)

            headers = {'origin': 'http://testserver'}
            c_root = _make_client(root_home, user_home)
            c_a = _make_client(prof_a, user_home)

            # Default: active profile only
            cfg_root = c_root.get('/analytics/config').json()
            self.assertIs(cfg_root['config']['include_other_profiles'], False)
            self.assertEqual(cfg_root['sources']['hermes']['paths_count'], 1)
            self.assertEqual(cfg_root['sources']['hermes']['profile_scope'], 'active_profile')
            sum_root = c_root.get('/analytics/summary?window=30d&tz=UTC').json()
            self.assertEqual(sum_root['totals']['total_tokens'], 1000)
            h_src = next(s for s in sum_root['by_source'] if s['id'] == 'hermes')
            self.assertEqual(h_src['profile_scope'], 'active_profile')
            self.assertEqual(h_src['paths_count'], 1)

            # Named profile A is isolated from root and B by default
            sum_a = c_a.get('/analytics/summary?window=30d&tz=UTC').json()
            self.assertEqual(sum_a['totals']['total_tokens'], 2000)

            # Reject non-booleans (including explicit null) with HTTP 422
            for bad in (None, 'true', 'false', 1, 0, ['true'], {}):
                r_bad = c_root.post('/analytics/config', json={'include_other_profiles': bad}, headers=headers)
                self.assertEqual(r_bad.status_code, 422, f'expected 422 for {bad!r}')

            # Explicit boolean True enables cross-profile analytics on root only (profile A stays isolated)
            r_on = c_root.post('/analytics/config', json={'include_other_profiles': True}, headers=headers)
            self.assertEqual(r_on.status_code, 200, r_on.text)
            self.assertIs(r_on.json()['config']['include_other_profiles'], True)
            self.assertEqual(r_on.json()['sources']['hermes']['paths_count'], 3)
            self.assertEqual(r_on.json()['sources']['hermes']['profile_scope'], 'all_profiles')
            self.assertEqual(c_root.get('/analytics/summary?window=30d&tz=UTC').json()['totals']['total_tokens'], 7000)
            self.assertEqual(c_a.get('/analytics/summary?window=30d&tz=UTC').json()['totals']['total_tokens'], 2000)

            # Partial POST preserves True; explicit null while enabled returns 422
            self.assertEqual(c_root.post('/analytics/config', json={'include_other_profiles': None}, headers=headers).status_code, 422)
            r_part = c_root.post('/analytics/config', json={'retention_days': 60}, headers=headers)
            self.assertEqual(r_part.status_code, 200)
            self.assertIs(r_part.json()['config']['include_other_profiles'], True)

            # Immediate opt-out purges cached sibling DBs without needing refresh=true
            r_off = c_root.post('/analytics/config', json={'include_other_profiles': False}, headers=headers)
            self.assertEqual(r_off.status_code, 200)
            self.assertEqual(r_off.json()['sources']['hermes']['paths_count'], 1)
            self.assertEqual(c_root.get('/analytics/summary?window=30d&tz=UTC').json()['totals']['total_tokens'], 1000)
            cache_doc = json.loads(UA.usage_cache_path(root_home).read_text(encoding='utf-8'))
            self.assertEqual(list(cache_doc['files'].keys()), [f'hermes::{(root_home / "state.db").resolve()}'])

    def test_ytd_and_custom_date_range_backend_api_and_cli(self):
        import os
        import subprocess
        import sys
        from unittest import mock
        from datetime import date, datetime, timedelta, timezone
        from fastapi.testclient import TestClient
        from dashboard import plugin_api as PA
        from dashboard import usage_analytics as UA

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            hermes_home = tmp / 'hermes_home'
            hermes_home.mkdir()
            # Seed two Codex JSONL turns: one earlier this year (or Jan 2) and one today
            now_day = datetime.now(timezone.utc).date()
            jan2 = date(now_day.year, 1, 2)
            if jan2 > now_day:
                jan2 = now_day
            codex_sessions = tmp / 'codex' / 'sessions' / str(now_day.year)
            codex_sessions.mkdir(parents=True)
            log_path = codex_sessions / 'rollout-ytd.jsonl'
            rows = [
                {
                    'timestamp': f'{jan2.isoformat()}T10:00:00Z',
                    'type': 'turn_context',
                    'payload': {'model': 'gpt-5.4'},
                },
                {
                    'timestamp': f'{jan2.isoformat()}T10:00:05Z',
                    'type': 'event_msg',
                    'payload': {
                        'type': 'token_count',
                        'info': {'last_token_usage': {'input_tokens': 1000, 'cached_input_tokens': 200, 'output_tokens': 100}},
                    },
                },
                {
                    'timestamp': f'{now_day.isoformat()}T12:00:00Z',
                    'type': 'event_msg',
                    'payload': {
                        'type': 'token_count',
                        'info': {'last_token_usage': {'input_tokens': 500, 'cached_input_tokens': 0, 'output_tokens': 50}},
                    },
                },
            ]
            log_path.write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')

            # Set unlimited retention so Jan 2 is never pruned
            UA.write_analytics_config(hermes_home, {'retention_days': 'unlimited'})

            env_patch = {
                'HERMES_HOME': str(hermes_home),
                'HOME': str(tmp),
                'CODEX_HOME': str(tmp / 'codex'),
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                # YTD via engine
                ytd = UA.build_usage_summary(hermes_home, window='ytd', tz='UTC', refresh=True)
                self.assertEqual(ytd['window'], 'ytd')
                self.assertEqual(ytd['start_date'], f'{now_day.year}-01-01')
                self.assertEqual(ytd['end_date'], now_day.isoformat())
                self.assertEqual(ytd['days_in_range'], (now_day - date(now_day.year, 1, 1)).days + 1)
                self.assertFalse(ytd['retention_clipped'])
                self.assertEqual(ytd['totals']['total_tokens'], 1650)

                # Custom single-day range matching today only
                cust_today = UA.build_usage_summary(
                    hermes_home,
                    window='custom',
                    start_date=now_day.isoformat(),
                    end_date=now_day.isoformat(),
                    tz='UTC',
                )
                self.assertEqual(cust_today['window'], 'custom')
                self.assertEqual(cust_today['days_in_range'], 1)
                self.assertEqual(cust_today['totals']['total_tokens'], 550)

                # Multi-year custom range formats bucket labels with year and flags retention_clipped when finite
                UA.write_analytics_config(hermes_home, {'retention_days': 92})
                prev_year_start = f'{now_day.year - 1}-12-30'
                prev_year_end = f'{now_day.year}-01-02'
                cross_year = UA.build_usage_summary(
                    hermes_home,
                    window='custom',
                    start_date=prev_year_start,
                    end_date=prev_year_end,
                    tz='UTC',
                )
                self.assertEqual(cross_year['days_in_range'], 4)
                self.assertIn(str(now_day.year - 1), cross_year['buckets'][0]['label'])
                self.assertIn(str(now_day.year), cross_year['buckets'][-1]['label'])
                self.assertTrue(cross_year['retention_clipped'])

                # Validation errors
                with self.assertRaises(ValueError):
                    UA.build_usage_summary(hermes_home, window='custom', tz='UTC')
                with self.assertRaises(ValueError):
                    UA.build_usage_summary(hermes_home, window='custom', start_date='2026-12-10', end_date='2026-12-01', tz='UTC')
                with self.assertRaises(ValueError):
                    UA.build_usage_summary(hermes_home, window='custom', start_date='2010-01-01', end_date='2026-12-01', tz='UTC')

                # FastAPI endpoint check
                from fastapi import FastAPI
                ctrl = PA.AccountController(home=hermes_home)
                ctrl.agy.live_home = tmp
                app = FastAPI()
                app.include_router(PA.create_router(ctrl))
                client = TestClient(app)
                r_ok = client.get(f'/analytics/summary?window=custom&start_date={now_day.isoformat()}&end_date={now_day.isoformat()}&tz=UTC')
                self.assertEqual(r_ok.status_code, 200, r_ok.text)
                self.assertEqual(r_ok.json()['days_in_range'], 1)
                r_bad = client.get('/analytics/summary?window=custom&start_date=2026-12-10&end_date=2026-12-01&tz=UTC')
                self.assertEqual(r_bad.status_code, 422)
                r_ytd_inv = client.get('/inventory?window=ytd&tz=UTC')
                self.assertEqual(r_ytd_inv.status_code, 200, r_ytd_inv.text)
                self.assertEqual(r_ytd_inv.json()['analytics']['window'], 'ytd')

                # CLI check
                cli = Path(__file__).resolve().parents[1] / 'skills' / 'accounts-limits' / 'scripts' / 'accounts_usage_cli.py'
                env_cli = dict(os.environ)
                env_cli.update(env_patch)
                proc = subprocess.run(
                    [sys.executable, str(cli), '--json', 'analytics', '--window', 'custom',
                     '--start-date', now_day.isoformat(), '--end-date', now_day.isoformat(), '--tz', 'UTC'],
                    env=env_cli, capture_output=True, text=True, check=True,
                )
                cli_out = json.loads(proc.stdout)
                self.assertEqual(cli_out['window'], 'custom')
                self.assertEqual(cli_out['days_in_range'], 1)

    def test_antigravity_disabled_five_hour_row_and_eligibility_error(self):
        AQ = _load_mod('accounts_limits._antigravity_quota_v5_test', DASH / 'antigravity_quota.py')
        sample = (
            'Gemini Models\tWeekly Limit Remaining\t83%\t2026-12-20T16:12:00Z\n'
            'Gemini Models\tFive Hour Limit Remaining\t35%\t2026-12-14T01:10:07Z\n'
            'Claude and GPT models\tWeekly Limit Remaining\t0%\t2026-12-18T00:05:25Z\n'
            'Claude and GPT models\tFive Hour Limit Remaining\tdisabled\t\n'
        )
        windows = AQ.parse_usage(sample)
        self.assertEqual(len(windows), 3)
        self.assertEqual(windows[0]['remaining_percent'], 83.0)
        self.assertEqual(windows[1]['remaining_percent'], 35.0)
        self.assertEqual(windows[2]['remaining_percent'], 0.0)
        self.assertEqual(windows[2]['used_percent'], 100.0)

        reason = AQ._classify_agy_error(1, 'error: Eligibility check failed: Your current account is not eligible for Antigravity.', '')
        self.assertIn('eligibility/verification', reason.lower())

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            hermes_home = tmp / '.hermes'
            hermes_home.mkdir()
            (hermes_home / 'config.yaml').write_text('credential_pool_strategies: {}\n', encoding='utf-8')
            (hermes_home / 'auth.json').write_text(json.dumps({'credential_pool': {'openai-codex': []}}), encoding='utf-8')
            slot_a = hermes_home / 'account-controls' / 'antigravity' / 'accounts' / 'A' / '.gemini' / 'antigravity-cli'
            slot_a.mkdir(parents=True)
            (slot_a / 'antigravity-oauth-token').write_text('{"token": "placeholder-1234567890"}', encoding='utf-8')
            ctrl = API.AccountController(home=hermes_home)
            ctrl.agy.live_home = tmp
            ctrl.fetch_antigravity = lambda home: (_ for _ in ()).throw(AQ.AntigravityQuotaError(reason))
            res = ctrl.usage('antigravity-A', refresh=True)
            self.assertEqual(len(res['accounts']), 1)
            self.assertFalse(res['accounts'][0]['available'])
            self.assertEqual(res['accounts'][0]['unavailable_reason'], reason)

    def test_analytics_by_provider_and_dynamic_plugin_limits(self):
        import sqlite3
        from types import SimpleNamespace
        import importlib.util

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            hermes_home = tmp / '.hermes'
            hermes_home.mkdir()
            db_path = hermes_home / 'state.db'
            now_ts = datetime.now(timezone.utc).timestamp()
            con = sqlite3.connect(db_path)
            con.execute('''CREATE TABLE session_model_usage (
                session_id TEXT, model TEXT, billing_provider TEXT,
                input_tokens INT, output_tokens INT, cache_read_tokens INT,
                cache_write_tokens INT, reasoning_tokens INT, estimated_cost_usd REAL,
                api_call_count INT, first_seen REAL, last_seen REAL
            )''')
            con.execute(
                'INSERT INTO session_model_usage VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                ('s1', 'claude-opus-5-5', 'claude-subscription-directsdk-experimental', 1000, 500, 200, 0, 0, 0.0, 3, now_ts, now_ts),
            )
            con.execute(
                'INSERT INTO session_model_usage VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                ('s2', 'gemini-4-neon', 'antigravity-subscription-directsdk', 2000, 400, 0, 0, 0, 0.0, 2, now_ts, now_ts),
            )
            con.execute(
                'INSERT INTO session_model_usage VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                ('s3', 'gpt-6.2-sol', 'openai-codex', 3000, 600, 500, 0, 0, 0.0, 4, now_ts, now_ts),
            )
            con.commit()
            con.close()

            # Full analytics by_provider + provider_filter
            fake_discovered = {
                'custom-sub-plugin': {'id': 'custom-sub-plugin', 'label': 'Custom Sub Plugin', 'installed': True, 'plugin_source': 'user', 'has_usage_hook': True},
            }
            with mock.patch.object(UA, '_discover_installed_hermes_providers', return_value=fake_discovered):
                summary = UA.build_usage_summary(hermes_home, user_home=tmp, window='7d', tz='UTC', refresh=True)
                prov_ids = [p['id'] for p in summary['by_provider']]
                self.assertIn('claude-subscription-directsdk-experimental', prov_ids)
                self.assertIn('antigravity-subscription-directsdk', prov_ids)
                self.assertIn('openai-codex', prov_ids)
                self.assertIn('custom-sub-plugin', prov_ids)

                filtered = UA.build_usage_summary(
                    hermes_home, user_home=tmp, window='7d', tz='UTC',
                    provider_filter='claude-subscription-directsdk-experimental',
                )
                self.assertEqual(filtered['provider_filter'], 'claude-subscription-directsdk-experimental')
                self.assertEqual(filtered['totals']['total_tokens'], 1700)
                self.assertEqual([m['model'] for m in filtered['by_model']], ['claude-opus-5-5'])
                # Full by_provider list remains visible when filtered
                self.assertIn('antigravity-subscription-directsdk', [p['id'] for p in filtered['by_provider']])

            # Catalog plugin_api dynamic plugin discovery & reset_at handling
            cat_api_path = Path(__file__).resolve().parents[1] / 'catalog' / 'dashboard' / 'plugin_api.py'
            spec = importlib.util.spec_from_file_location('test_cat_plugin_api_dyn', cat_api_path)
            assert spec is not None and spec.loader is not None
            cat_api = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cat_api)
            fake_snap = SimpleNamespace(
                available=True,
                plan='Pro',
                unavailable_reason=None,
                details=('Extra usage: off',),
                windows=[SimpleNamespace(label='Weekly', used_percent=25.0, reset_at=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc))],
            )
            snap_dict = cat_api._snapshot_to_dict('custom-sub-plugin', fake_snap)
            self.assertTrue(snap_dict['ok'])
            self.assertEqual(snap_dict['windows'][0]['resets_at'], '2026-12-20T00:00:00+00:00')
            self.assertEqual(snap_dict['details'], ['Extra usage: off'])

            unavail_snap = SimpleNamespace(
                available=False,
                plan=None,
                unavailable_reason='login required',
                details=(),
                windows=(),
            )
            unavail_dict = cat_api._snapshot_to_dict('claude-subscription-directsdk-experimental', unavail_snap)
            self.assertFalse(unavail_dict['ok'])
            self.assertEqual(unavail_dict['error'], 'login required')


if __name__ == '__main__':
    unittest.main()
