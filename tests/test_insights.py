"""Offline regression tests for report isolation, evidence and exports."""
import base64
import io
import sqlite3
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree as ET
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_profile_selection import load


class Reports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / 'hermes'
        self.now = datetime.now(timezone.utc)
        self.day = self.now.date().isoformat()
        for path, tokens in [(self.home, 1000000), (self.home / 'profiles' / 'B', 500000)]:
            path.mkdir(parents=True)
            with sqlite3.connect(path / 'state.db') as db:
                db.execute('CREATE TABLE sessions (id TEXT, model TEXT, started_at TEXT, input_tokens INTEGER, output_tokens INTEGER, billing_provider TEXT)')
                for i in [0, 1]:
                    db.execute('INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?)', (str(i), 'gpt-5', (self.now - timedelta(days=i)).isoformat(), tokens // (i+1), 0, 'openai-codex'))
            db.close()
        self.ua = load('dashboard/usage_analytics.py', 'insights_ua')

    def report(self, **kw):
        return self.ua.build_usage_summary(self.home, user_home=self.home.parent, window='custom', start_date=self.day, end_date=self.day, tz='UTC', source_filter='hermes', **kw)

    def test_ambient_chat_never_overrides_an_explicit_chat(self):
        plugin = load('plugin_init.py', 'pin_test')
        with patch.object(plugin._load_runtime(), 'current_session_ids', return_value=['different-chat']):
            self.assertEqual(plugin._active_session_ids(['current-chat']), ['current-chat'])

    def test_usage_observer_matches_dispatch_and_never_uses_pool_cursor(self):
        from types import SimpleNamespace as NS
        plugin = load('plugin_init.py', 'observer_test')
        pool = NS(provider='openai-codex', entry_id_for_api_key=lambda _: 'a')
        agent = NS(provider='openai-codex', model='gpt-5', _credential_pool=pool,
                   api_key='synthetic', _credential_pool_entry_id='a')
        core = NS(add_session_usage=lambda *a, **k: 7)
        with patch.object(plugin._load_runtime(), 'default_hermes_home', return_value=self.home):
            plugin._observe_usage(core)
            plugin._observe_usage(core)
            self.assertEqual(core.add_session_usage(agent, NS(input_tokens=42, cache_read_tokens=5)), 7)
            agent._credential_pool_entry_id='b'
            self.assertEqual(core.add_session_usage(agent, NS(input_tokens=310)), 7)
        self.assertEqual(self.report(provider_filter='openai-codex', account_filter='a')['totals']['total_tokens'], 47)
        self.assertEqual(self.report(provider_filter='openai-codex', account_filter='b')['totals']['total_tokens'], 0)
        self.assertNotIn(b'synthetic', self.ua._account_db(self.home).read_bytes())

    def test_limit_pace(self):
        now = self.now
        reset = (now + timedelta(hours=4)).isoformat()
        self.assertEqual(self.ua.limit_forecast('5h', 50, reset, now), (now + timedelta(hours=1)).isoformat())
        for used in (0, 1, None, 100):
            self.assertIsNone(self.ua.limit_forecast('5h', used, reset, now))
        self.assertIsNone(self.ua.limit_forecast('unrecognized', 90, reset, now))

    def test_scoped_report(self):
        self.ua.write_analytics_config(self.home, {'include_other_profiles': True, 'budget_usd': 1})
        a = self.report()['insights']
        self.assertEqual(a['previous']['total_tokens'], 750000)
        self.assertEqual(a['budget_alert'], 'exceeded')
        self.assertGreater(a['forecast_30d_usd'], 0)
        self.assertEqual({r['profile']:r['total_tokens'] for r in a['by_profile']}, {'default':1000000, 'B':500000})
        self.ua.write_analytics_config(self.home / 'profiles' / 'B', {'share_usage':False})
        b = self.report()['insights']
        self.assertEqual(b['previous']['total_tokens'], 500000)
        self.assertEqual([r['profile'] for r in b['by_profile']], ['default'])
        with self.assertRaises(ValueError):
            self.report(provider_filter='openai-codex', account_filter='a')

    def test_account_observations_do_not_double_count(self):
        for key, n in [('a', 310), ('b', 480)]:
            self.ua.record_account_usage(self.home, 'openai-codex', key, 'gpt-5', {'input_tokens':n})
        self.assertEqual(self.report()['totals']['total_tokens'], 1000000)
        for key, n in [('a', 310), ('b', 480), ('unknown', 0)]:
            a = self.report(provider_filter='openai-codex', account_filter=key)
            self.assertEqual(a['totals']['total_tokens'], n)
            self.assertEqual(a['account_attribution'], 'observed' if n else 'unavailable')

    def test_endpoints(self):
        for prefix in ['', 'catalog/']:
            with self.subTest(prefix=prefix):
                m = load(prefix + 'dashboard/plugin_api.py', 'report_api')
                app = FastAPI()
                inv = {'providers':[{'provider':'openai-codex','accounts':[{'id':'one', 'label':'Personal','secret':'never'}]}]}
                if prefix:
                    app.include_router(m.router)
                    patches = [patch.object(m, '_hermes_home',return_value=self.home),patch.object(m, '_build_status', return_value=inv)]
                else:
                    c = m.AccountController(home=self.home)
                    c.agy.live_home=self.home.parent
                    app.include_router(m.create_router(c))
                    patches = [patch.object(c, '_check_scope'),patch.object(c, 'accounts_catalog',return_value=inv)]
                with patches[0], patches[1], TestClient(app) as client:
                    opts = client.get('/analytics/accounts')
                    self.assertEqual(opts.json()['accounts'][0]['label'],'Personal')
                    self.assertNotIn('never',opts.text)
                    url='/analytics/summary?source=hermes&provider=openai-codex&account='
                    self.assertEqual(client.get(url+'two').status_code,422)
                    self.assertEqual(client.get(url+'one').json()['account_attribution'],'unavailable')
                    for bad in [True, -3, '1', None]:
                        self.assertEqual(client.post('/analytics/config',json={'budget_usd':bad},headers={'origin':'http://testserver'}).status_code,422)
                    for fmt in ['csv','xlsx']:
                        res = client.get('/analytics/export?source=hermes&format='+fmt)
                        self.assertEqual(res.status_code,200,res.text[:100])
                        out=base64.b64decode(res.json()['base64'])
                        saved = client.post('/analytics/export?source=hermes&format='+fmt, json={}, headers={'origin':'http://testserver'})
                        self.assertEqual(saved.status_code, 200, saved.text[:100])
                        stored = Path(saved.json()['stored_path'])
                        self.assertTrue(stored.is_relative_to(self.home))
                        self.assertTrue(stored.is_file())
                        if fmt == 'csv':
                            self.assertEqual(stored.read_bytes(), out)
                        # Only parse XML generated above by our own test fixture.
                        if fmt=='xlsx':
                            with zipfile.ZipFile(io.BytesIO(out)) as book:
                                for name in book.namelist():
                                    ET.fromstring(book.read(name))
                                out = book.read('xl/worksheets/sheet1.xml')
                        self.assertIn(b'1500000',out)
                        self.assertNotIn(b'never',out)