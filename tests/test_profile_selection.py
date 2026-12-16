"""Synthetic, offline profile-selection and privacy regressions for both editions."""
import importlib.util
import os
import json
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pathlib import Path
import sqlite3
import tempfile
import unittest
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str((ROOT / path).parent))
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.pop(0)
    return mod


class ProfileSelectionTest(unittest.TestCase):
    def test_default_does_not_enumerate_other_profiles(self):
        for path in ('dashboard/usage_analytics.py', 'catalog/dashboard/usage_analytics.py'):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as tmp:
                ua = load(path, 'isolation_boundary')
                root = Path(tmp) / 'hermes'
                active = root / 'profiles' / 'a'
                active.mkdir(parents=True)
                (active / 'state.db').touch()
                with patch.object(ua, 'list_eligible_profiles', side_effect=AssertionError('unexpected discovery')):
                    self.assertEqual(ua.discover_source_locations(active, user_home=Path(tmp))['hermes']['paths'], [str(active / 'state.db')])
                    ua.build_usage_summary(active, user_home=Path(tmp), window='ytd')
                    ua.write_analytics_config(active, {'share_usage': False})

    def test_selection_revocation_and_cache_in_both_editions(self):
        for edition, path in enumerate(('dashboard/usage_analytics.py', 'catalog/dashboard/usage_analytics.py')):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as tmp:
                ua = load(path, 'selection_ua_' + str(edition))
                root = Path(tmp) / 'hermes'
                a = root / 'profiles' / 'A'
                b = root / 'profiles' / 'B'
                for home, count in ((root, 100), (a, 200), (b, 400)):
                    home.mkdir(parents=True, exist_ok=True)
                    con = sqlite3.connect(home / 'state.db')
                    con.execute('CREATE TABLE sessions (id TEXT, model TEXT, started_at TEXT, input_tokens INTEGER, output_tokens INTEGER, billing_provider TEXT)')
                    con.execute('INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?)', ('s', 'gpt-5', datetime.now(timezone.utc).isoformat(), count, 0, 'synthetic-provider'))
                    con.commit(); con.close()
                user = Path(tmp) / 'empty-user'; user.mkdir()
                def total(home):
                    return ua.build_usage_summary(home, user_home=user, window='ytd', tz='UTC')['totals']['total_tokens']
                self.assertEqual(total(root), 100)
                self.assertEqual(ua.list_eligible_profiles(root), {'active_profile': 'default', 'profiles': ['default', 'A', 'B']})
                ua.write_analytics_config(root, {'include_other_profiles': True, 'selected_profiles': ['B']})
                self.assertEqual(total(root), 400)
                self.assertEqual(next(s for s in ua.build_usage_summary(root, user_home=user)['by_source'] if s['id']=='hermes')['profile_scope'], 'selected_profiles')
                ua.write_analytics_config(b, {'share_usage': False})
                self.assertEqual(total(root), 0)
                self.assertNotIn(str(b / 'state.db'), json.dumps(json.loads(ua.usage_cache_path(root).read_text())))
                ua.write_analytics_config(root, {'selected_profiles': []})
                self.assertEqual(total(root), 300)
                ua.write_analytics_config(root, {'include_other_profiles': False})
                self.assertEqual(ua.read_analytics_config(root)['selected_profiles'], [])
                self.assertEqual(total(root), 100)
                for bad in (None, 'B', [1], ['../B'], ['B', 'B'], ['missing']):
                    with self.assertRaises(ValueError):
                        ua.write_analytics_config(root, {'selected_profiles': bad})
                for bad in (None, 1, 'false'):
                    with self.assertRaises(ValueError):
                        ua.write_analytics_config(root, {'share_usage': bad})
                self.assertEqual(total(root), 100)

    def test_full_http_picker_and_strict_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'hermes'
            b = root / 'profiles' / 'B'; b.mkdir(parents=True)
            (root / 'state.db').touch(); (b / 'state.db').touch()
            ua = load('dashboard/usage_analytics.py', 'full_api_selection_ua')
            api = load('dashboard/plugin_api.py', 'full_api_selection_api')
            controller = api.AccountController(home=root)
            controller.agy.live_home = Path(tmp) / 'empty-user'
            controller.agy.live_home.mkdir()
            app = FastAPI(); app.include_router(api.create_router(controller))
            with patch.object(api, '_load_analytics_module', return_value=ua), patch.dict(os.environ, {'HOME': tmp, 'HERMES_HOME': str(root)}):
                client = TestClient(app)
                self.assertEqual(client.get('/analytics/profiles').json(), {'active_profile': 'default', 'profiles': ['default', 'B']})
                for bad in (None, 'false', 1):
                    self.assertEqual(client.post('/analytics/config', json={'share_usage': bad}, headers={'origin': 'http://testserver'}).status_code, 422)
                response = client.post('/analytics/config', json={'include_other_profiles': True, 'selected_profiles': ['B']}, headers={'origin': 'http://testserver'})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['sources']['hermes']['profile_scope'], 'selected_profiles')
                self.assertEqual(response.json()['config']['selected_profiles'], ['B'])
                self.assertTrue(response.json()['capabilities']['profile_selection'])

    def test_catalog_http_selection_and_private_name_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'hermes'
            b = root / 'profiles' / 'B'
            b.mkdir(parents=True)
            (b / 'state.db').touch()
            root.mkdir(exist_ok=True)
            (root / 'state.db').touch()
            ua = load('catalog/dashboard/usage_analytics.py', 'api_selection_ua')
            api = load('catalog/dashboard/plugin_api.py', 'api_selection_api')
            app = FastAPI(); app.include_router(api.router)
            with patch.object(api, '_hermes_home', return_value=root), patch.object(api, '_load_analytics', return_value=ua), patch.dict(os.environ, {'HOME': tmp, 'HERMES_HOME': str(root)}):
                client = TestClient(app)
                self.assertEqual(client.get('/analytics/profiles').json(), {'active_profile': 'default', 'profiles': ['default', 'B']})
                for field in ('include_other_profiles', 'share_usage'):
                    for bad in (None, 1, 'true'):
                        self.assertEqual(client.post('/analytics/config', json={field: bad}).status_code, 422)
                for bad in (None, 'B', [1], ['../B'], ['missing']):
                    self.assertEqual(client.post('/analytics/config', json={'selected_profiles': bad}).status_code, 422)
                response = client.post('/analytics/config', json={'include_other_profiles': True, 'selected_profiles': ['B']})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['config']['selected_profiles'], ['B'])
                self.assertEqual(response.json()['sources']['hermes']['profile_scope'], 'selected_profiles')
                self.assertTrue(response.json()['capabilities']['profile_selection'])
                ua.write_analytics_config(b, {'share_usage': False})
                self.assertNotIn('B', client.get('/analytics/profiles').text)
                self.assertEqual(client.get('/analytics/config').json()['config']['selected_profiles'], [])
                self.assertTrue(client.get('/analytics/config').json()['config']['selection_unavailable'])
                self.assertEqual(client.post('/analytics/config', json={'selected_profiles': ['B']}).status_code, 422)
                response = client.post('/analytics/config', json={'include_other_profiles': False})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['config']['selected_profiles'], [])

    def test_linked_storage_is_rejected(self):
        for edition, path in enumerate(('dashboard/usage_analytics.py', 'catalog/dashboard/usage_analytics.py')):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as tmp:
                ua = load(path, 'storage_security_' + str(edition))
                root = Path(tmp) / 'hermes'; root.mkdir()
                outside = Path(tmp) / 'outside'; outside.mkdir()
                (root / 'account-controls').symlink_to(outside, target_is_directory=True)
                with self.assertRaises(ValueError):
                    ua.write_analytics_config(root, {'include_other_profiles': True})
                with self.assertRaises(ValueError):
                    ua.refresh_and_load_cache(root, user_home=outside)
                self.assertEqual(list(outside.iterdir()), [])

    def test_symlink_and_invalid_persisted_selection_fail_closed(self):
        for edition, path in enumerate(('dashboard/usage_analytics.py', 'catalog/dashboard/usage_analytics.py')):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as tmp:
                ua = load(path, 'selection_security_' + str(edition))
                root = Path(tmp) / 'hermes'; (root / 'profiles').mkdir(parents=True)
                outside = Path(tmp) / 'outside'; outside.mkdir()
                (outside / 'state.db').touch()
                (root / 'profiles' / 'linked').symlink_to(outside, target_is_directory=True)
                self.assertEqual(ua.list_eligible_profiles(root)['profiles'], ['default'])
                with self.assertRaises(ValueError):
                    ua.write_analytics_config(root, {'include_other_profiles': True, 'selected_profiles': ['linked']})
                ua.analytics_config_path(root).parent.mkdir(parents=True, exist_ok=True)
                ua.analytics_config_path(root).write_text(json.dumps({'include_other_profiles': True, 'selected_profiles': ['linked']}))
                cfg = ua.read_analytics_config(root)
                self.assertTrue(cfg['selection_unavailable'])
                self.assertEqual(ua._allowed_profile_dbs(root, cfg), [])
                self.assertEqual(ua.public_analytics_config(root, cfg)['selected_profiles'], [])
