"""Tests for Catalog Edition Hermes profile-isolation analytics controls."""

from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
CATALOG_DASHBOARD = REPO_ROOT / 'catalog' / 'dashboard'


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _seed_hermes_db(db_path: Path, model: str, input_tokens: int, output_tokens: int, ts_iso: str) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    try:
        con.execute(
            '''
            CREATE TABLE session_model_usage (
                session_id TEXT,
                model TEXT,
                first_seen TEXT,
                last_seen TEXT,
                input_tokens INTEGER,
                output_tokens INTEGER,
                cache_read_tokens INTEGER,
                cache_write_tokens INTEGER,
                reasoning_tokens INTEGER,
                estimated_cost_usd REAL,
                call_count INTEGER
            )
            '''
        )
        con.execute(
            '''
            INSERT INTO session_model_usage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (f'sess-{model}', model, ts_iso, ts_iso, input_tokens, output_tokens, 0, 0, 0, 0.0, 1),
        )
        con.commit()
    finally:
        con.close()


def _hermes_source(summary_payload: dict) -> dict:
    for item in summary_payload.get('by_source', []):
        if item.get('id') == 'hermes':
            return item
    raise AssertionError('hermes source entry missing from summary by_source')


class CatalogProfileIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self._tmp.name)
        self.fake_user_home = self.tmp_root / 'user_home'
        self.fake_user_home.mkdir(parents=True, exist_ok=True)

        self.root_home = self.fake_user_home / '.hermes'
        self.profile_a = self.root_home / 'profiles' / 'A'
        self.profile_b = self.root_home / 'profiles' / 'B'
        self.root_home.mkdir(parents=True, exist_ok=True)
        self.profile_a.mkdir(parents=True, exist_ok=True)
        self.profile_b.mkdir(parents=True, exist_ok=True)

        now_dt = datetime.now(timezone.utc).replace(minute=15, second=0, microsecond=0)
        self.ts_iso = now_dt.isoformat()
        self.hour_key = now_dt.strftime('%Y-%m-%dT%H')

        _seed_hermes_db(self.root_home / 'state.db', 'root-model', 700, 300, self.ts_iso)
        _seed_hermes_db(self.profile_a / 'state.db', 'profile-a-model', 1400, 600, self.ts_iso)
        _seed_hermes_db(self.profile_b / 'state.db', 'profile-b-model', 2100, 900, self.ts_iso)

        self._env_keys = (
            'HOME', 'HERMES_HOME', 'CODEX_HOME', 'CLAUDE_CONFIG_DIR',
            'OPENCODE_DATA_DIR', 'XDG_DATA_HOME', 'PI_CODING_AGENT_DIR',
            'GROK_HOME', 'ANTIGRAVITY_DATA_DIR',
        )
        self._saved_env = {k: os.environ.get(k) for k in self._env_keys}
        for k in self._env_keys:
            os.environ.pop(k, None)
        os.environ['HOME'] = str(self.fake_user_home)
        os.environ['HERMES_HOME'] = str(self.root_home)

        self.ua = _load_module('test_catalog_usage_analytics', CATALOG_DASHBOARD / 'usage_analytics.py')
        self.api = _load_module('test_catalog_plugin_api', CATALOG_DASHBOARD / 'plugin_api.py')
        app = FastAPI()
        app.include_router(self.api.router, prefix='/api/plugins/accounts-limits')
        self.client = TestClient(app)

    def tearDown(self) -> None:
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def _use_profile(self, home: Path) -> None:
        os.environ['HERMES_HOME'] = str(home)

    def test_unlabelled_pool_identity_does_not_follow_priority(self):
        first = self.api._sanitize_row({'id': 'row-1', 'priority': 0}, 0)
        moved = self.api._sanitize_row({'id': 'row-1', 'priority': 1}, 1)
        other = self.api._sanitize_row({'id': 'row-2', 'priority': 0}, 0)
        self.assertEqual(first['label'], moved['label'])
        self.assertNotEqual(first['label'], other['label'])
        self.assertEqual(self.api._sanitize_row({'label': 'Work', 'id': 'row-2'}, 1)['label'], 'Work')

    def test_pool_order_preserves_zero_priority_and_rejects_non_display_fields(self):
        from types import ModuleType
        from unittest.mock import patch
        public = ModuleType('agent.credential_pool')
        entries = [
            {'id': 'second', 'priority': 1, 'source': 'not-for-display'},
            {'id': 'first', 'priority': 0, 'last_error_reason': 'not-for-display',
             'base_url': 'https://example.invalid/?extra=not-for-display',
             'access_token': 'not-for-display', 'label': {'nested': 'not-for-display'}},
            {'id': 'broken', 'priority': 'not-numeric'},
        ]
        setattr(public, 'read_credential_pool', lambda: {'fixture': entries})
        with patch.dict(sys.modules, {'agent.credential_pool': public}):
            rows = self.api._read_public_pools()['fixture']
        self.assertEqual([row['id'] for row in rows], ['first', 'second', 'broken'])
        self.assertNotIn('not-for-display', str(rows))

    def test_explicit_boolean_true_only(self) -> None:
        self.assertIs(self.ua.default_analytics_config()['include_other_profiles'], False)

        for bad in ('true', 'True', '1', 'yes', 1, 2, ['true'], {'enabled': True}, None, False):
            norm = self.ua.normalize_analytics_config({'include_other_profiles': bad})
            self.assertIs(norm['include_other_profiles'], False, f'expected False for {bad!r}')
            written = self.ua.write_analytics_config(self.root_home, {'include_other_profiles': bad})
            self.assertIs(written['include_other_profiles'], False, f'expected False write for {bad!r}')
            locs = self.ua.discover_source_locations(
                self.root_home, user_home=self.fake_user_home, include_other_profiles=bad  # type: ignore[arg-type]
            )
            self.assertEqual(len(locs['hermes']['paths']), 1, f'expected 1 path for {bad!r}')

        self.assertIs(self.ua.normalize_analytics_config({'include_other_profiles': True})['include_other_profiles'], True)
        locs_all = self.ua.discover_source_locations(
            self.root_home, user_home=self.fake_user_home, include_other_profiles=True
        )
        self.assertEqual(len(locs_all['hermes']['paths']), 3)

        # API endpoint rejects all non-booleans (including null) with 422 and keeps scope isolated
        self._use_profile(self.root_home)
        for bad in (None, 'true', 'false', '1', 'yes', 1, 0, ['true'], {}):
            resp = self.client.post('/api/plugins/accounts-limits/analytics/config', json={'include_other_profiles': bad})
            self.assertEqual(resp.status_code, 422, f'expected 422 for {bad!r}, got {resp.status_code}')
        cfg_resp = self.client.get('/api/plugins/accounts-limits/analytics/config')
        self.assertEqual(cfg_resp.status_code, 200)
        self.assertIs(cfg_resp.json()['config']['include_other_profiles'], False)
        self.assertEqual(cfg_resp.json()['sources']['hermes']['paths_count'], 1)
        self.assertEqual(cfg_resp.json()['sources']['hermes']['profile_scope'], 'active_profile')

        # Partial POST omitting include_other_profiles succeeds and preserves False
        partial_off = self.client.post('/api/plugins/accounts-limits/analytics/config', json={'retention_days': 60})
        self.assertEqual(partial_off.status_code, 200)
        self.assertIs(partial_off.json()['config']['include_other_profiles'], False)

        # After enabling opt-in, explicit null is still rejected with 422 (never silently 200)
        opt_on = self.client.post('/api/plugins/accounts-limits/analytics/config', json={'include_other_profiles': True})
        self.assertEqual(opt_on.status_code, 200)
        self.assertIs(opt_on.json()['config']['include_other_profiles'], True)
        null_while_on = self.client.post('/api/plugins/accounts-limits/analytics/config', json={'include_other_profiles': None})
        self.assertEqual(null_while_on.status_code, 422)
        # Omitting include_other_profiles on unrelated POST preserves True, and explicit False turns it off
        partial_on = self.client.post('/api/plugins/accounts-limits/analytics/config', json={'retention_days': 92})
        self.assertEqual(partial_on.status_code, 200)
        self.assertIs(partial_on.json()['config']['include_other_profiles'], True)
        opt_off = self.client.post('/api/plugins/accounts-limits/analytics/config', json={'include_other_profiles': False})
        self.assertEqual(opt_off.status_code, 200)
        self.assertIs(opt_off.json()['config']['include_other_profiles'], False)

        # Even if analytics-config.json on disk is tampered with a string/int truthy value, stay isolated
        cpath = self.ua.analytics_config_path(self.root_home)
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_text(json.dumps({'include_other_profiles': 'true'}), encoding='utf-8')
        cfg_after = self.client.get('/api/plugins/accounts-limits/analytics/config').json()
        self.assertIs(cfg_after['config']['include_other_profiles'], False)
        self.assertEqual(cfg_after['sources']['hermes']['paths_count'], 1)
        self.assertEqual(cfg_after['sources']['hermes']['profile_scope'], 'active_profile')
        summ = self.client.get('/api/plugins/accounts-limits/analytics/summary?window=30d&tz=UTC').json()
        self.assertEqual(summ['totals']['total_tokens'], 1000)
        self.assertEqual(_hermes_source(summ)['paths_count'], 1)
        self.assertEqual(_hermes_source(summ)['profile_scope'], 'active_profile')

    def test_root_a_b_config_and_summary_default_and_opt_in(self) -> None:
        expectations = [
            (self.root_home, 1000, 'root-model'),
            (self.profile_a, 2000, 'profile-a-model'),
            (self.profile_b, 3000, 'profile-b-model'),
        ]
        for home, expected_tokens, expected_model in expectations:
            self._use_profile(home)
            cfg_r = self.client.get('/api/plugins/accounts-limits/analytics/config')
            self.assertEqual(cfg_r.status_code, 200)
            cfg_body = cfg_r.json()
            self.assertIs(cfg_body['config']['include_other_profiles'], False)
            self.assertEqual(cfg_body['sources']['hermes']['paths_count'], 1)
            self.assertEqual(cfg_body['sources']['hermes']['profile_scope'], 'active_profile')

            sum_r = self.client.get('/api/plugins/accounts-limits/analytics/summary?window=30d&tz=UTC')
            self.assertEqual(sum_r.status_code, 200)
            sum_body = sum_r.json()
            self.assertEqual(sum_body['totals']['total_tokens'], expected_tokens)
            self.assertEqual([m['model'] for m in sum_body['by_model']], [expected_model])
            h_src = _hermes_source(sum_body)
            self.assertEqual(h_src['paths_count'], 1)
            self.assertEqual(h_src['files_scanned'], 1)
            self.assertEqual(h_src['archived_files'], 0)
            self.assertEqual(h_src['total_tokens'], expected_tokens)
            self.assertEqual(h_src['profile_scope'], 'active_profile')

        # Explicit opt-in on each profile aggregates root + A + B (6000 tokens)
        for home, _, _ in expectations:
            self._use_profile(home)
            post_r = self.client.post(
                '/api/plugins/accounts-limits/analytics/config',
                json={'include_other_profiles': True},
            )
            self.assertEqual(post_r.status_code, 200)
            post_body = post_r.json()
            self.assertIs(post_body['config']['include_other_profiles'], True)
            self.assertEqual(post_body['sources']['hermes']['paths_count'], 3)
            self.assertEqual(post_body['sources']['hermes']['profile_scope'], 'all_profiles')

            sum_body = self.client.get('/api/plugins/accounts-limits/analytics/summary?window=30d&tz=UTC').json()
            self.assertEqual(sum_body['totals']['total_tokens'], 6000)
            self.assertEqual(
                {m['model'] for m in sum_body['by_model']},
                {'root-model', 'profile-a-model', 'profile-b-model'},
            )
            h_src = _hermes_source(sum_body)
            self.assertEqual(h_src['paths_count'], 3)
            self.assertEqual(h_src['files_scanned'], 3)
            self.assertEqual(h_src['total_tokens'], 6000)
            self.assertEqual(h_src['profile_scope'], 'all_profiles')

    def test_per_profile_settings_and_immediate_opt_out(self) -> None:
        # Enable opt-in ONLY on profile A
        self._use_profile(self.profile_a)
        r_on = self.client.post(
            '/api/plugins/accounts-limits/analytics/config',
            json={'include_other_profiles': True},
        )
        self.assertEqual(r_on.status_code, 200)
        sum_a_on = self.client.get('/api/plugins/accounts-limits/analytics/summary?window=30d&tz=UTC').json()
        self.assertEqual(sum_a_on['totals']['total_tokens'], 6000)

        # Root and B remain isolated with their own per-profile config = False
        for home, expected_tokens in ((self.root_home, 1000), (self.profile_b, 3000)):
            self._use_profile(home)
            cfg_body = self.client.get('/api/plugins/accounts-limits/analytics/config').json()
            self.assertIs(cfg_body['config']['include_other_profiles'], False)
            self.assertEqual(cfg_body['sources']['hermes']['paths_count'], 1)
            self.assertEqual(cfg_body['sources']['hermes']['profile_scope'], 'active_profile')
            sum_body = self.client.get('/api/plugins/accounts-limits/analytics/summary?window=30d&tz=UTC').json()
            self.assertEqual(sum_body['totals']['total_tokens'], expected_tokens)
            self.assertEqual(_hermes_source(sum_body)['profile_scope'], 'active_profile')

        # Confirm A's cache currently has all 3 Hermes DBs before opt-out
        cache_a_path = self.ua.usage_cache_path(self.profile_a)
        cached_before = json.loads(cache_a_path.read_text(encoding='utf-8'))
        hermes_keys_before = [k for k in cached_before['files'] if k.startswith('hermes::')]
        self.assertEqual(len(hermes_keys_before), 3)

        # Immediate opt-out on A (without refresh=true)
        self._use_profile(self.profile_a)
        r_off = self.client.post(
            '/api/plugins/accounts-limits/analytics/config',
            json={'include_other_profiles': False},
        )
        self.assertEqual(r_off.status_code, 200)
        self.assertIs(r_off.json()['config']['include_other_profiles'], False)
        self.assertEqual(r_off.json()['sources']['hermes']['paths_count'], 1)
        self.assertEqual(r_off.json()['sources']['hermes']['profile_scope'], 'active_profile')

        sum_a_off = self.client.get('/api/plugins/accounts-limits/analytics/summary?window=30d&tz=UTC&refresh=false').json()
        self.assertEqual(sum_a_off['totals']['total_tokens'], 2000)
        self.assertEqual([m['model'] for m in sum_a_off['by_model']], ['profile-a-model'])
        h_src = _hermes_source(sum_a_off)
        self.assertEqual(h_src['paths_count'], 1)
        self.assertEqual(h_src['files_scanned'], 1)
        self.assertEqual(h_src['archived_files'], 0)
        self.assertEqual(h_src['profile_scope'], 'active_profile')

        # Out-of-scope DBs are purged from A's cache on disk
        cached_after = json.loads(cache_a_path.read_text(encoding='utf-8'))
        hermes_keys_after = [k for k in cached_after['files'] if k.startswith('hermes::')]
        self.assertEqual(hermes_keys_after, [f'hermes::{(self.profile_a / "state.db").resolve()}'])

    def test_pre_upgrade_cache_purges_other_profiles_by_default(self) -> None:
        # Simulate upgrading from fe050c06: legacy config without include_other_profiles
        # and a cache already populated with root, A (archived), and B DB entries.
        self._use_profile(self.profile_b)
        cfg_path = self.ua.analytics_config_path(self.profile_b)
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps({'retention_days': 92}), encoding='utf-8')

        def _cache_entry(db: Path, model: str, inp: int, out: int, archived: bool = False) -> dict:
            st = db.stat()
            return {
                'source': 'hermes',
                'mtime_ns': int(st.st_mtime_ns),
                'size': int(st.st_size),
                'archived': archived,
                'hourly': {
                    self.hour_key: {
                        model: {
                            'input_tokens': inp,
                            'cached_input_tokens': 0,
                            'cache_creation_tokens': 0,
                            'output_tokens': out,
                            'reasoning_tokens': 0,
                            'recorded_cost_usd': 0.0,
                            'turns': 1,
                        }
                    }
                },
            }

        pre_cache = {
            'version': self.ua.ANALYTICS_CONTRACT_VERSION,
            'updated_at': self.ts_iso,
            'files': {
                f'hermes::{(self.root_home / "state.db").resolve()}': _cache_entry(self.root_home / 'state.db', 'root-model', 700, 300, False),
                f'hermes::{(self.profile_a / "state.db").resolve()}': _cache_entry(self.profile_a / 'state.db', 'profile-a-model', 1400, 600, True),
                f'hermes::{(self.profile_b / "state.db").resolve()}': _cache_entry(self.profile_b / 'state.db', 'profile-b-model', 2100, 900, False),
            },
        }
        cache_b_path = self.ua.usage_cache_path(self.profile_b)
        cache_b_path.write_text(json.dumps(pre_cache), encoding='utf-8')

        cfg_body = self.client.get('/api/plugins/accounts-limits/analytics/config').json()
        self.assertIs(cfg_body['config']['include_other_profiles'], False)
        self.assertEqual(cfg_body['sources']['hermes']['paths_count'], 1)
        self.assertEqual(cfg_body['sources']['hermes']['profile_scope'], 'active_profile')

        sum_body = self.client.get('/api/plugins/accounts-limits/analytics/summary?window=30d&tz=UTC&refresh=false').json()
        self.assertEqual(sum_body['totals']['total_tokens'], 3000)
        self.assertEqual([m['model'] for m in sum_body['by_model']], ['profile-b-model'])
        h_src = _hermes_source(sum_body)
        self.assertEqual(h_src['paths_count'], 1)
        self.assertEqual(h_src['files_scanned'], 1)
        self.assertEqual(h_src['archived_files'], 0)
        self.assertEqual(h_src['profile_scope'], 'active_profile')

        cleaned = json.loads(cache_b_path.read_text(encoding='utf-8'))
        self.assertEqual(
            [k for k in cleaned['files'] if k.startswith('hermes::')],
            [f'hermes::{(self.profile_b / "state.db").resolve()}'],
        )

    def test_missing_active_db_stays_isolated_and_supports_opt_in_and_opt_out(self) -> None:
        empty_profile = self.root_home / 'profiles' / 'empty'
        empty_profile.mkdir(parents=True, exist_ok=True)
        self._use_profile(empty_profile)

        # Seed a pre-upgrade cache containing sibling/root DBs even though active DB is missing
        cache_empty_path = self.ua.usage_cache_path(empty_profile)
        cache_empty_path.parent.mkdir(parents=True, exist_ok=True)
        cache_empty_path.write_text(json.dumps({
            'version': self.ua.ANALYTICS_CONTRACT_VERSION,
            'updated_at': self.ts_iso,
            'files': {
                f'hermes::{(self.root_home / "state.db").resolve()}': {
                    'source': 'hermes',
                    'mtime_ns': int((self.root_home / 'state.db').stat().st_mtime_ns),
                    'size': int((self.root_home / 'state.db').stat().st_size),
                    'archived': False,
                    'hourly': {
                        self.hour_key: {
                            'root-model': {
                                'input_tokens': 700, 'cached_input_tokens': 0,
                                'cache_creation_tokens': 0, 'output_tokens': 300,
                                'reasoning_tokens': 0, 'recorded_cost_usd': 0.0, 'turns': 1,
                            }
                        }
                    },
                }
            },
        }), encoding='utf-8')

        # Default off: missing active DB -> 0 tokens, 0 paths, pre-upgrade sibling entry purged
        cfg_off = self.client.get('/api/plugins/accounts-limits/analytics/config').json()
        self.assertIs(cfg_off['config']['include_other_profiles'], False)
        self.assertEqual(cfg_off['sources']['hermes']['paths_count'], 0)
        self.assertEqual(cfg_off['sources']['hermes']['profile_scope'], 'active_profile')

        sum_off = self.client.get('/api/plugins/accounts-limits/analytics/summary?window=30d&tz=UTC&refresh=false').json()
        self.assertEqual(sum_off['totals']['total_tokens'], 0)
        self.assertEqual(sum_off['by_model'], [])
        h_off = _hermes_source(sum_off)
        self.assertEqual(h_off['paths_count'], 0)
        self.assertEqual(h_off['files_scanned'], 0)
        self.assertEqual(h_off['archived_files'], 0)
        self.assertEqual(h_off['total_tokens'], 0)
        self.assertEqual(h_off['profile_scope'], 'active_profile')
        cleaned_cache = json.loads(cache_empty_path.read_text(encoding='utf-8'))
        self.assertEqual([k for k in cleaned_cache['files'] if k.startswith('hermes::')], [])

        # Opt-in: discovers root + A + B (3 existing DBs, active still missing)
        post_on = self.client.post(
            '/api/plugins/accounts-limits/analytics/config',
            json={'include_other_profiles': True},
        ).json()
        self.assertIs(post_on['config']['include_other_profiles'], True)
        self.assertEqual(post_on['sources']['hermes']['paths_count'], 3)
        self.assertEqual(post_on['sources']['hermes']['profile_scope'], 'all_profiles')

        sum_on = self.client.get('/api/plugins/accounts-limits/analytics/summary?window=30d&tz=UTC').json()
        self.assertEqual(sum_on['totals']['total_tokens'], 6000)
        h_on = _hermes_source(sum_on)
        self.assertEqual(h_on['paths_count'], 3)
        self.assertEqual(h_on['files_scanned'], 3)
        self.assertEqual(h_on['profile_scope'], 'all_profiles')

        # Immediate opt-out back to active-only: returns to 0
        post_off = self.client.post(
            '/api/plugins/accounts-limits/analytics/config',
            json={'include_other_profiles': False},
        ).json()
        self.assertIs(post_off['config']['include_other_profiles'], False)
        self.assertEqual(post_off['sources']['hermes']['paths_count'], 0)
        self.assertEqual(post_off['sources']['hermes']['profile_scope'], 'active_profile')

        sum_reoff = self.client.get('/api/plugins/accounts-limits/analytics/summary?window=30d&tz=UTC&refresh=false').json()
        self.assertEqual(sum_reoff['totals']['total_tokens'], 0)
        self.assertEqual(_hermes_source(sum_reoff)['paths_count'], 0)
        self.assertEqual(_hermes_source(sum_reoff)['files_scanned'], 0)
        self.assertEqual(_hermes_source(sum_reoff)['archived_files'], 0)
        self.assertEqual(_hermes_source(sum_reoff)['profile_scope'], 'active_profile')

    def test_ytd_and_custom_range_preserve_profile_isolation_and_validate_dates(self):
        self._use_profile(self.root_home)
        now_day = datetime.now(timezone.utc).date()
        expected_ytd_days = (now_day - now_day.replace(month=1, day=1)).days + 1

        r_ytd = self.client.get('/api/plugins/accounts-limits/analytics/summary?window=ytd&tz=UTC')
        self.assertEqual(r_ytd.status_code, 200, r_ytd.text)
        ytd = r_ytd.json()
        self.assertEqual(ytd['window'], 'ytd')
        self.assertEqual(ytd['start_date'], f'{now_day.year}-01-01')
        self.assertEqual(ytd['end_date'], now_day.isoformat())
        self.assertEqual(len(ytd['buckets']), expected_ytd_days)
        # Active-profile isolation preserved on YTD (root-model only = 1000 tokens)
        self.assertEqual(ytd['totals']['total_tokens'], 1000)
        self.assertEqual([m['model'] for m in ytd['by_model']], ['root-model'])

        # Custom single-day range matching today
        today_iso = now_day.isoformat()
        r_custom = self.client.get(
            f'/api/plugins/accounts-limits/analytics/summary?window=custom&start_date={today_iso}&end_date={today_iso}&tz=UTC'
        )
        self.assertEqual(r_custom.status_code, 200, r_custom.text)
        cust = r_custom.json()
        self.assertEqual(cust['window'], 'custom')
        self.assertEqual(cust['days_in_range'], 1)
        self.assertEqual(len(cust['buckets']), 1)
        self.assertEqual(cust['totals']['total_tokens'], 1000)

        # Missing or inverted custom dates return 422
        r_missing = self.client.get('/api/plugins/accounts-limits/analytics/summary?window=custom&tz=UTC')
        self.assertEqual(r_missing.status_code, 422)
        r_inv = self.client.get(
            '/api/plugins/accounts-limits/analytics/summary?window=custom&start_date=2026-12-10&end_date=2026-12-01&tz=UTC'
        )
        self.assertEqual(r_inv.status_code, 422)

        # /inventory supports ytd and custom too
        r_inv_ytd = self.client.get('/api/plugins/accounts-limits/inventory?window=ytd&tz=UTC')
        self.assertEqual(r_inv_ytd.status_code, 200, r_inv_ytd.text)
        self.assertEqual(r_inv_ytd.json()['analytics']['window'], 'ytd')


if __name__ == '__main__':
    unittest.main()
