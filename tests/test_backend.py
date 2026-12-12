import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('account_controls_api', ROOT / 'dashboard' / 'plugin_api.py')
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.fake_home = self.home / 'user-home'
        (self.fake_home / '.claude').mkdir(parents=True)
        (self.fake_home / '.claude.json').write_text(json.dumps({'oauthAccount': {'emailAddress': 'claude@example.com'}}))
        self.old_home = os.environ.get('HERMES_HOME')
        self.old_user_home = os.environ.get('HOME')
        os.environ['HERMES_HOME'] = str(self.home)
        os.environ['HOME'] = str(self.fake_home)
        self.config = self.home / 'config.yaml'
        self.config.write_text('credential_pool_strategies:\n  openai-codex: round_robin\nunrelated: preserve\n')
        self.rows = [dict(id='a',label='acct-primary',auth_type='oauth',priority=1,access_token='SECRET_A',refresh_token='REFRESH_A',last_status='ok'),dict(id='b',label='acct-secondary',auth_type='oauth',priority=0,access_token='SECRET_B',refresh_token='REFRESH_B',last_status='ok')]
        (self.home/'auth.json').write_text(json.dumps({'version':1,'credential_pool':{'openai-codex':self.rows}}))
        self.controller = api.AccountController(self.home, require_default=False)
        self.controller.fetch_antigravity=lambda home: {'windows': [], 'fetched_at': api.now_iso()}
        agy_root=self.home/'agy'
        for key in ('A','B'):
            slot=agy_root/key/'.gemini'/'antigravity-cli'; slot.mkdir(parents=True)
            (slot/'antigravity-oauth-token').write_text('TOKEN_'+key*20)
        (agy_root/'active').write_text('A\n')
        (self.home/'proc').mkdir()
        self.controller.agy=api.AgyAccounts(root=agy_root,live=self.home/'live-token',backups=self.home/'agy-backups',proc=self.home/'proc')
    def tearDown(self):
        if self.old_home is None: os.environ.pop('HERMES_HOME',None)
        else: os.environ['HERMES_HOME']=self.old_home
        if self.old_user_home is None: os.environ.pop('HOME',None)
        else: os.environ['HOME']=self.old_user_home
        self.tmp.cleanup()
    def test_status_is_read_only_and_redacts_secrets(self):
        before={p.name:p.read_bytes() for p in [self.config,self.home/'auth.json']}
        s=self.controller.status()
        self.assertEqual(s['mode'],'pool_ba')
        self.assertEqual({r['key'] for r in s['accounts']},{'A','B'})
        self.assertNotIn('SECRET',json.dumps(s))
        self.assertNotIn('REFRESH',json.dumps(s))
        self.assertEqual(before,{p.name:p.read_bytes() for p in [self.config,self.home/'auth.json']})

    def test_apply_modes_preserves_tokens_cooldowns_and_unrelated_config(self):
        for mode,strategy,first in [('a_first','fill_first','A'),('b_first','fill_first','B'),('pool_ab','round_robin','A'),('pool_ba','round_robin','B')]:
            saved=self.controller.apply_mode(mode,self.controller.status()['revision'])
            self.assertEqual(saved['mode'],mode)
            self.assertEqual(saved['strategy'],strategy)
            self.assertEqual(saved['accounts'][0]['key'],first)
            rows=json.loads((self.home/'auth.json').read_text())['credential_pool']['openai-codex']
            self.assertEqual({r['access_token'] for r in rows},{'SECRET_A','SECRET_B'})
            self.assertIn('preserve',self.config.read_text())
    def test_stale_revision_rejected_without_writes(self):
        before=self.config.read_bytes()
        with self.assertRaises(api.ControlError) as raised:self.controller.apply_mode('b_first','old')
        self.assertEqual(raised.exception.status,409)
        self.assertEqual(before,self.config.read_bytes())
    def test_unknown_extra_credential_blocks_changes(self):
        p=self.home/'auth.json';auth=json.loads(p.read_text());auth['credential_pool']['openai-codex'].append(dict(id='extra',label='device_code',priority=2));p.write_text(json.dumps(auth))
        status=self.controller.status();self.assertTrue(status['warnings'])
        with self.assertRaises(api.ControlError):self.controller.apply_mode('b_first',status['revision'])
    def test_invalid_mode_rejected(self):
        with self.assertRaises(api.ControlError) as raised:self.controller.apply_mode('delete_all',self.controller.status()['revision'])
        self.assertEqual(raised.exception.status,422)

    def test_pending_update_blocks_mode_change(self):
        (self.home/'accounts-limits.pending.json').write_text('{}')
        s=self.controller.status(); self.assertTrue(s['warnings'])
        with self.assertRaises(api.ControlError):self.controller.apply_mode('a_first',s['revision'])
    def test_usage_queries_both_explicit_tokens_read_only_and_caches(self):
        from types import SimpleNamespace
        calls=[]
        def fetch(provider,**kw):
            calls.append((provider,kw))
            return SimpleNamespace(available=True,plan='test-plan',windows=(),unavailable_reason=None,fetched_at=api.datetime.now(api.timezone.utc))
        self.controller.fetch_usage=fetch
        first=self.controller.usage();second=self.controller.usage()
        self.assertEqual([r["fetched_at"] for r in first["accounts"]], [r["fetched_at"] for r in second["accounts"]])
        self.assertTrue(all(r["refresh_coalesced"] is False for r in second["accounts"]))
        self.assertEqual(len(calls),3)
        codex=[kw for p,kw in calls if p=='openai-codex']
        self.assertEqual({kw['api_key'] for kw in codex},{'SECRET_A','SECRET_B'})
        self.assertTrue(all(kw['read_only'] for kw in codex))
        self.assertNotIn('SECRET',json.dumps(first))
    def test_slot_remap_drops_cached_usage(self):
        from unittest.mock import patch
        seen = []
        self.controller.fetch_usage = lambda provider, **kw: seen.append(kw['api_key'])
        self.assertEqual(self.controller.usage('A')['accounts'][0]['label'], 'acct-primary')
        with patch.dict(os.environ, {'HERMES_ACCOUNT_SLOT_MAP': '{"acct-primary":"B","acct-secondary":"A"}'}):
            moved = self.controller.usage('A', refresh=True)['accounts'][0]
            self.assertEqual(moved['label'], 'acct-secondary')
            self.assertFalse(moved['refresh_coalesced'])
            self.assertEqual(seen, ['SECRET_A', 'SECRET_B'])

    def test_targeted_refresh_coalesces_and_keeps_other_accounts(self):
        from types import SimpleNamespace
        calls=[]
        def fetch(provider,**kw):
            calls.append((provider,kw))
            return SimpleNamespace(available=True,plan=str(len(calls)),windows=(),fetched_at=api.datetime.now(api.timezone.utc))
        self.controller.fetch_usage=fetch
        a=self.controller.usage('A')
        self.assertEqual([r['key'] for r in a['accounts']],['A'])
        b=self.controller.usage('B')
        self.assertEqual([r['key'] for r in b['accounts']],['B'])
        cached=self.controller.usage('A',refresh=True)
        self.assertEqual(len(calls),2)
        self.assertTrue(cached['accounts'][0]['refresh_coalesced'])
        self.assertGreaterEqual(cached['accounts'][0]['cache_age_seconds'],0)
        self.assertEqual(cached['accounts'][0]['fetched_at'],a['accounts'][0]['fetched_at'])
        self.assertEqual([r['key'] for r in self.controller.usage()['accounts']],['A','B','claude','antigravity-A','antigravity-B','antigravity'])
        self.assertEqual(len(calls),3)

    def test_antigravity_is_independent_cached_and_failure_is_explicit(self):
        from unittest.mock import patch
        from importlib.util import spec_from_file_location, module_from_spec
        spec=spec_from_file_location('quota',ROOT/'dashboard'/'antigravity_quota.py')
        quota=module_from_spec(spec);spec.loader.exec_module(quota)
        text='\n'.join(f'{g}\t{w}\t25%\t2026-11-24T18:34:05Z' for g in quota.GROUPS for w in quota.WINDOWS)
        windows=quota.parse_usage(text)
        self.assertEqual(len(windows),4)
        self.assertTrue(all(w['used_percent']==75 and w['remaining_percent']==25 for w in windows))
        for invalid in (text.replace('25%','101%',1),'\n'.join(l for l in text.splitlines() if not l.startswith('Claude and GPT models\tWeekly')),text+'\n'+text.splitlines()[0],text.replace('Z','',1)):
            with self.assertRaises(ValueError):quota.parse_usage(invalid)
        calls=[]
        self.controller.fetch_antigravity=lambda home: (calls.append(1) or {'windows':windows,'fetched_at':api.now_iso()})
        first=self.controller.usage('antigravity')['accounts'][0]
        second=self.controller.usage('antigravity',refresh=True)['accounts'][0]
        self.assertEqual(len(calls),1);self.assertTrue(second['refresh_coalesced'])
        self.assertEqual(first['fetched_at'],second['fetched_at'])
        self.assertIsNone(first['plan'])
        with patch.object(api.time,'monotonic',return_value=api.time.monotonic()+40):
            self.controller.fetch_antigravity=lambda home: (_ for _ in ()).throw(ValueError('PRIVATE'))
            failed=self.controller.usage('antigravity')['accounts'][0]
        self.assertFalse(failed['available']);self.assertEqual(failed['windows'],[])
        self.assertNotIn('PRIVATE',json.dumps(failed))
        self.assertNotEqual(first['fetched_at'],failed['fetched_at'])

    def test_antigravity_partial_fresh_account_and_per_account_homes(self):
        from importlib.util import spec_from_file_location, module_from_spec
        spec=spec_from_file_location('quota',ROOT/'dashboard'/'antigravity_quota.py')
        quota=module_from_spec(spec);spec.loader.exec_module(quota)
        weekly='\n'.join(f'{g}\tWeekly Limit Remaining\t100%\t2026-11-27T23:26:30Z' for g in quota.GROUPS)
        self.assertEqual(len(quota.parse_usage(weekly)),2)
        homes=[]
        self.controller.fetch_antigravity=lambda home: (homes.append(str(home)) or {'windows':quota.parse_usage(weekly),'fetched_at':api.now_iso()})
        rows={r['key']:r for r in self.controller.usage()['accounts']}
        # Live account A reads the live login (live_home); B reads its isolated slot.
        self.assertEqual(homes,[str(self.controller.agy.live_home),str(self.controller.agy.root/'B')])
        self.assertTrue(rows['antigravity-A']['live']);self.assertFalse(rows['antigravity-B']['live'])
        self.assertEqual(rows['antigravity']['agy_account'],'A')
        self.assertEqual(rows['antigravity']['windows'],rows['antigravity-A']['windows'])
        self.assertNotIn('TOKEN_',json.dumps(rows))
        # Legacy alias is served from A's cache, not a second fetch.
        self.controller.usage('antigravity');self.assertEqual(len(homes),2)

    def test_antigravity_missing_slot_is_explicit_unavailable(self):
        (self.controller.agy.slot_token('B')).unlink()
        calls=[]
        self.controller.fetch_antigravity=lambda home:(calls.append(home) or {'windows':[],'fetched_at':api.now_iso()})
        row=self.controller.usage('antigravity-B')['accounts'][0]
        self.assertFalse(row['available']);self.assertIn('Sign in to slot B on this host first.',row['unavailable_reason']);self.assertEqual(calls,[])

    def test_antigravity_select_swaps_live_token_with_backup(self):
        agy=self.controller.agy
        agy.live.write_text(agy.slot_token('A').read_text()+'_REFRESHED')
        checked=[];agy.fetch=lambda home: checked.append(str(home))
        status=self.controller.antigravity_status()
        self.assertEqual(status['active'],'A');self.assertEqual(status['workers_running'],0)
        self.assertNotIn('TOKEN_',json.dumps(status))
        result=self.controller.antigravity_select('B',status['revision'])
        self.assertEqual(result['active'],'B');self.assertEqual(checked,[str(agy.root/'B')])
        self.assertEqual(agy.live.read_text(),'TOKEN_'+'B'*20)
        self.assertTrue(agy.slot_token('A').read_text().endswith('_REFRESHED'))  # outgoing refreshed token kept
        backups=list(agy.backups.iterdir());self.assertEqual(len(backups),1)
        self.assertTrue((backups[0]/agy.live.name).read_text().endswith('_REFRESHED'))
        self.assertNotIn('TOKEN_',json.dumps(result))
        with self.assertRaises(api.ControlError) as stale:self.controller.antigravity_select('A',status['revision'])
        self.assertEqual(stale.exception.status,409)

    def test_antigravity_select_refuses_failed_check_missing_slot_and_running_workers(self):
        agy=self.controller.agy
        agy.live.write_text('LIVE_TOKEN_A_LONG')
        def broken(home): raise ValueError('PRIVATE')
        agy.fetch=broken
        with self.assertRaises(api.ControlError) as failed:self.controller.antigravity_select('B',agy.status()['revision'])
        self.assertEqual(failed.exception.status,409);self.assertNotIn('PRIVATE',failed.exception.message)
        self.assertEqual(agy.live.read_text(),'LIVE_TOKEN_A_LONG');self.assertEqual(agy.active(),'A')
        agy.fetch=lambda home: None
        proc=agy.proc/'4242';proc.mkdir()
        (proc/'cmdline').write_bytes(b'/usr/local/bin/agy\0--input-format\0stream-json\0')
        usage_proc=agy.proc/'4243';usage_proc.mkdir()
        (usage_proc/'cmdline').write_bytes(b'/usr/local/bin/agy\0--print\0/usage\0')
        self.assertEqual(agy.workers(),[4242])
        with self.assertRaises(api.ControlError) as busy:self.controller.antigravity_select('B',agy.status()['revision'])
        self.assertEqual(busy.exception.status,409);self.assertEqual(agy.active(),'A')
        killed=[]
        def kill(pid,sig): killed.append(pid); (agy.proc/str(pid)/'cmdline').write_bytes(b'')
        agy.kill=kill
        result=self.controller.antigravity_select('B',agy.status()['revision'],stop_workers=True)
        self.assertEqual(killed,[4242]);self.assertEqual(result['stopped_workers'],1);self.assertEqual(result['active'],'B')
        agy.slot_token('A').unlink()
        with self.assertRaises(api.ControlError) as missing:self.controller.antigravity_select('A',agy.status()['revision'])
        self.assertIn('Sign in to Antigravity slot A on this host first.',missing.exception.message);self.assertEqual(agy.active(),'B')

    def test_antigravity_select_http_guards(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app=FastAPI();app.include_router(api.create_router(self.controller))
        self.controller.agy.fetch=lambda home: None
        self.controller.agy.live.write_text('LIVE_TOKEN_A_LONG')
        with TestClient(app) as client:
            status=client.get('/antigravity/accounts').json()
            self.assertEqual([a['key'] for a in status['accounts']],['A','B'])
            self.assertEqual(client.post('/antigravity/select',json={'account':'C','revision':status['revision']}).status_code,422)
            self.assertEqual(client.post('/antigravity/select',json={'account':'B','revision':status['revision'],'extra':1}).status_code,422)
            self.assertEqual(client.post('/antigravity/select',json={'account':'B','revision':status['revision']},headers={'Origin':'https://evil.example'}).status_code,403)
            self.assertEqual(client.get('/antigravity/accounts',headers={'X-Hermes-Profile':'other'}).status_code,403)
            ok=client.post('/antigravity/select',json={'account':'B','revision':status['revision']})
            self.assertEqual(ok.status_code,200);self.assertEqual(ok.json()['active'],'B')
            self.assertEqual(client.get('/usage?account=antigravity-B').json()['accounts'][0]['key'],'antigravity-B')

    def test_antigravity_http_scope_and_no_other_provider_calls(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app=FastAPI();app.include_router(api.create_router(self.controller))
        self.controller.fetch_usage=lambda *a,**kw: (_ for _ in ()).throw(AssertionError('other provider'))
        with TestClient(app) as client:
            response=client.get('/usage?account=antigravity')
            self.assertEqual(response.status_code,200)
            self.assertEqual([x['key'] for x in response.json()['accounts']],['antigravity'])
            self.assertEqual(client.get('/usage?account=antigravity',headers={'X-Hermes-Profile':'other'}).status_code,403)

    def test_usage_http_invalid_account_and_refresh(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app=FastAPI();app.include_router(api.create_router(self.controller))
        self.controller.fetch_usage=lambda *a,**kw:None
        with TestClient(app) as client:
            self.assertEqual(client.get('/usage?account=A&refresh=true').json()['accounts'][0]['key'],'A')
            self.assertEqual(client.get('/usage?account=invalid').status_code,422)

    def test_usage_failure_is_unavailable_not_zero(self):
        self.controller.fetch_usage=lambda *a,**kw: None
        s=self.controller.usage()
        self.assertTrue(all(not r['available'] for r in s['accounts'] if not r['key'].startswith('antigravity')))
        self.assertTrue(all(r['windows']==[] for r in s['accounts']))
    def test_http_routes_and_origin_guard(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app=FastAPI();app.include_router(api.create_router(self.controller),prefix='/api/plugins/accounts-limits')
        with TestClient(app) as client:
            s=client.get('/api/plugins/accounts-limits/status').json()
            self.assertEqual(client.post('/api/plugins/accounts-limits/mode',json={'mode':'a_first','revision':s['revision']},headers={'Origin':'https://evil.example'}).status_code,403)
            response=client.post('/api/plugins/accounts-limits/mode',json={'mode':'a_first','revision':s['revision']})
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(client.get('/api/plugins/accounts-limits/status').json()['mode'],'a_first')

    def test_other_profile_query_is_denied(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app=FastAPI();app.include_router(api.create_router(self.controller))
        with TestClient(app) as client:
            self.assertEqual(client.get('/status?profile=other').status_code,403)
            self.assertEqual(client.get('/usage',headers={'X-Hermes-Profile':'other'}).status_code,403)
    def test_failed_second_write_leaves_metadata_only_recovery_marker(self):
        from unittest.mock import patch
        with patch.object(self.controller,'_patch_strategy',side_effect=OSError('disk failure')):
            with self.assertRaises(api.ControlError) as raised:self.controller.apply_mode('a_first',self.controller.status()['revision'])
        self.assertEqual(raised.exception.status,503)
        marker=(self.home/'accounts-limits.pending.json').read_text()
        self.assertNotIn('SECRET',marker)
        self.assertNotIn('REFRESH',marker)
        self.assertTrue(self.controller.status()['warnings'])
    def test_mode_endpoint_rejects_unexpected_fields(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app=FastAPI();app.include_router(api.create_router(self.controller))
        with TestClient(app) as client:
            s=client.get('/status').json()
            r=client.post('/mode',json={'mode':'a_first','revision':s['revision'],'api_key':'not-allowed'})
            self.assertEqual(r.status_code,422)

    def test_duplicate_ids_or_tokens_block_changes(self):
        for field in ['id','access_token']:
            auth={'version':1,'credential_pool':{'openai-codex':json.loads(json.dumps(self.rows))}}
            auth['credential_pool']['openai-codex'][1][field]=auth['credential_pool']['openai-codex'][0][field]
            (self.home/'auth.json').write_text(json.dumps(auth))
            self.assertTrue(self.controller.status()['warnings'])
    def test_cross_scheme_origin_is_denied(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app=FastAPI();app.include_router(api.create_router(self.controller))
        with TestClient(app) as client:
            s=client.get('/status').json()
            self.assertEqual(client.post('/mode',json={'mode':'a_first','revision':s['revision']},headers={'Origin':'https://testserver'}).status_code,403)
    def test_cookie_request_without_origin_is_denied(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app=FastAPI();app.include_router(api.create_router(self.controller))
        with TestClient(app) as client:
            s=client.get('/status').json()
            self.assertEqual(client.post('/mode',json={'mode':'a_first','revision':s['revision']},headers={'Cookie':'session=fixture'}).status_code,403)

    def test_verified_dashboard_cookie_session_allows_desktop_json_writes_and_blocks_cross_site(self):
        from types import SimpleNamespace
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app=FastAPI()
        @app.middleware('http')
        async def attach_verified_session(request, call_next):
            if 'hermes_session_at=valid' in (request.headers.get('cookie') or ''):
                request.state.session = SimpleNamespace(provider='basic', user_id='operator')
            return await call_next(request)
        app.include_router(api.create_router(self.controller))
        cookie_hdr = {'Cookie': 'hermes_session_at=valid'}
        with TestClient(app) as client:
            # Electron fetchJsonViaOauthSession sends Cookie + application/json with no Origin
            for target in ('pool_ab', 'pool_ba', 'b_first', 'a_first'):
                s = client.get('/status', headers=cookie_hdr).json()
                r = client.post('/mode', json={'mode': target, 'revision': s['revision']}, headers=cookie_hdr)
                self.assertEqual(r.status_code, 200, (target, r.text))
                self.assertEqual(r.json()['mode'], target)
            # Cross-origin Origin, cross-site Sec-Fetch-Site, and cross-origin Referer remain blocked
            s = client.get('/status', headers=cookie_hdr).json()
            body = {'mode': 'pool_ab', 'revision': s['revision']}
            self.assertEqual(client.post('/mode', json=body, headers={**cookie_hdr, 'Origin': 'https://evil.example'}).status_code, 403)
            self.assertEqual(client.post('/mode', json=body, headers={**cookie_hdr, 'Sec-Fetch-Site': 'cross-site'}).status_code, 403)
            self.assertEqual(client.post('/mode', json=body, headers={**cookie_hdr, 'Referer': 'https://evil.example/page'}).status_code, 403)
    def test_usage_reads_are_account_scoped_in_native_cache(self):
        from types import SimpleNamespace
        calls=[]
        def fetch(provider,**kw):
            calls.append((provider,kw));return SimpleNamespace(available=True,plan=None,windows=(),fetched_at=api.datetime.now(api.timezone.utc))
        self.controller.fetch_usage=fetch;self.controller.usage()
        ids=[kw.get('identity_id') for p,kw in calls if p=='openai-codex']
        self.assertTrue(all(ids));self.assertEqual(len(set(ids)),2)

    def test_strategy_edit_preserves_concurrent_unrelated_change(self):
        from unittest.mock import patch
        real_lock, real_save = self.controller._auth_lock_and_save()
        def auth_write(*args,**kw):
            self.config.write_text(self.config.read_text().replace('unrelated: preserve','unrelated: changed-concurrently'))
            return real_save(*args,**kw)
        with patch.object(self.controller,'_auth_lock_and_save',return_value=(real_lock,auth_write)):
            self.controller.apply_mode('b_first',self.controller.status()['revision'])
        self.assertIn('changed-concurrently',self.config.read_text())
    def test_native_config_replacement_during_patch_is_detected(self):
        from unittest.mock import patch
        real_pwrite=os.pwrite
        before=self.config.read_text()
        def native_replace(fd,data,offset):
            p=self.home/'new-config.yaml';p.write_text(before.replace('unrelated: preserve','unrelated: concurrent-native-write'));p.replace(self.config)
            return real_pwrite(fd,data,offset)
        with patch.object(api.os,'pwrite',side_effect=native_replace):
            with self.assertRaises(api.ControlError):self.controller.apply_mode('b_first',self.controller.status()['revision'])
        self.assertIn('concurrent-native-write',self.config.read_text())
        self.assertTrue((self.home/'accounts-limits.pending.json').exists())

    def test_aliased_strategy_is_refused_without_changing_shared_scalar(self):
        self.config.write_text('shared: &pick round_robin\ncredential_pool_strategies:\n  openai-codex: *pick\nunrelated: preserve\n')
        before=self.config.read_text()
        with self.assertRaises(api.ControlError): self.controller.apply_mode('b_first',self.controller.status()['revision'])
        self.assertEqual(self.config.read_text(),before)

    def test_fill_first_without_trailing_space_upgrades_to_round_robin(self):
        self.config.write_text('credential_pool_strategies:\n  openai-codex: fill_first\nunrelated: preserve\n')
        s=self.controller.status()
        self.assertEqual(s['strategy'],'fill_first')
        pooled=self.controller.apply_mode('pool_ab',s['revision'])
        self.assertEqual(pooled['mode'],'pool_ab')
        self.assertEqual(pooled['strategy'],'round_robin')
        self.assertFalse((self.home/'accounts-limits.pending.json').exists())
        self.assertIn('openai-codex: round_robin\n',self.config.read_text())
        self.assertIn('unrelated: preserve\n',self.config.read_text())
        back=self.controller.apply_mode('b_first',pooled['revision'])
        self.assertEqual(back['mode'],'b_first')
        self.assertEqual(back['strategy'],'fill_first')
        self.assertFalse((self.home/'accounts-limits.pending.json').exists())
    def test_duplicate_native_principal_blocks_routing(self):
        from unittest.mock import patch
        try:
            import agent.credential_pool as _cp  # noqa: F401
            ctx = patch('agent.credential_pool._codex_principal_identity',return_value='same-principal')
        except ImportError:
            ctx = patch.object(api,'account_principal',return_value='same-principal')
        with ctx:
            self.assertTrue(self.controller.status()['warnings'])
            with self.assertRaises(api.ControlError):
                self.controller.apply_mode('a_first',self.controller.status()['revision'])

    def test_journal_cleanup_failure_keeps_recovery_marker(self):
        from unittest.mock import patch
        original=Path.unlink
        def fail_marker(path,*args,**kwargs):
            if path.name == 'accounts-limits.pending.json': raise OSError('private error')
            return original(path,*args,**kwargs)
        with patch.object(Path,'unlink',fail_marker):
            with self.assertRaises(api.ControlError) as raised:
                self.controller.apply_mode('a_first',self.controller.status()['revision'])
        self.assertEqual(raised.exception.status,503)
        self.assertTrue((self.home/'accounts-limits.pending.json').exists())

    def test_usage_generation_change_is_not_published(self):
        from types import SimpleNamespace
        def fetch(provider,**kw):
            auth=json.loads((self.home/'auth.json').read_text());auth['credential_pool']['openai-codex'][0]['access_token']='NEW_TOKEN';(self.home/'auth.json').write_text(json.dumps(auth))
            return SimpleNamespace(available=True,plan=None,windows=(),fetched_at=api.datetime.now(api.timezone.utc))
        self.controller.fetch_usage=fetch
        with self.assertRaises(api.ControlError) as raised:self.controller.usage()
        self.assertEqual(raised.exception.status,409)
        self.assertIsNone(self.controller._usage_cache)

    def test_fresh_usage_reports_cache_metadata(self):
        self.controller.fetch_usage=lambda *a,**kw:None
        item=self.controller.usage('B',refresh=True)['accounts'][0]
        self.assertEqual(item['cache_age_seconds'],0)
        self.assertFalse(item['refresh_coalesced'])

    def test_force_bypasses_ttl_after_five_seconds_and_normal_ttl_expires(self):
        from unittest.mock import patch
        calls=[]
        self.controller.fetch_usage=lambda *a,**kw:calls.append((a,kw))
        with patch.object(api.time,'monotonic',return_value=100): self.controller.usage('B')
        with patch.object(api.time,'monotonic',return_value=106): self.controller.usage('B',refresh=True)
        self.assertEqual(len(calls),2)
        with patch.object(api.time,'monotonic',return_value=120): self.controller.usage('B')
        self.assertEqual(len(calls),2)
        with patch.object(api.time,'monotonic',return_value=137): self.controller.usage('B')
        self.assertEqual(len(calls),3)

    def test_required_default_context_rejects_named_profile_even_without_query(self):
        from unittest.mock import patch
        controller=api.AccountController(self.home,require_default=True)
        try:
            import hermes_constants as _hc  # noqa: F401
            p_other = (patch('hermes_constants.get_default_hermes_root',return_value=self.home), patch('hermes_constants.get_hermes_home',return_value=self.home/'profiles/other'))
            p_same = (patch('hermes_constants.get_default_hermes_root',return_value=self.home), patch('hermes_constants.get_hermes_home',return_value=self.home))
        except ImportError:
            rt = api._load_runtime_module()
            p_other = (patch.object(rt,'root_hermes_home',return_value=self.home), patch.object(rt,'default_hermes_home',return_value=self.home/'profiles/other'))
            p_same = (patch.object(rt,'root_hermes_home',return_value=self.home), patch.object(rt,'default_hermes_home',return_value=self.home))
        with p_other[0], p_other[1]:
            for operation in (controller.status,controller.usage):
                with self.assertRaises(api.ControlError) as error:operation()
                self.assertEqual(error.exception.status,403)
        with p_same[0], p_same[1]:
            self.assertEqual(controller.status()['profile'],'default')

    def test_full_auth_preservation_except_owned_priorities(self):
        auth_path=self.home/'auth.json'
        auth=json.loads(auth_path.read_text())
        auth['unrelated']={'nested':['keep',123]}
        auth['credential_pool']['openai-codex'][0].update(last_error_reset_at=9999999999,last_error_message='keep',extra={'nested':True})
        auth_path.write_text(json.dumps(auth))
        self.controller.apply_mode('a_first',self.controller.status()['revision'])
        after=json.loads(auth_path.read_text())
        self.assertIn('updated_at',after)  # native auth writer owns this timestamp
        for store in (auth,after):
            store.pop('updated_at',None)
            for row in store['credential_pool']['openai-codex']:row.pop('priority',None)
        self.assertEqual(after,auth)

    def test_final_readback_failure_retains_recovery_marker(self):
        from unittest.mock import patch
        revision=self.controller.status()['revision']
        real=self.controller.status
        def status(*args,**kwargs):
            if (self.home/'accounts-limits.pending.json').exists():raise OSError('readback failed')
            return real(*args,**kwargs)
        with patch.object(self.controller,'status',side_effect=status):
            with self.assertRaises(api.ControlError):self.controller.apply_mode('a_first',revision)
        self.assertTrue((self.home/'accounts-limits.pending.json').exists())

    def test_antigravity_mode_pool_and_http_route(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        agy=self.controller.agy
        agy.fetch=lambda home: None
        agy.live.write_text('LIVE_TOKEN_A_LONG')
        status=self.controller.antigravity_status()
        self.assertEqual(status['mode'],'a_first')
        self.assertEqual(status['strategy'],'fill_first')
        pooled=self.controller.antigravity_mode('pool_ab',status['revision'])
        self.assertEqual(pooled['mode'],'pool_ab')
        self.assertEqual(pooled['strategy'],'round_robin')
        self.assertEqual(pooled['active'],'A')
        self.assertEqual(json.loads(agy.mode_file.read_text())['mode'],'pool_ab')
        # Switching to pool works even with running workers (does not kill them)
        proc=agy.proc/'5151'; proc.mkdir(parents=True,exist_ok=True)
        (proc/'cmdline').write_bytes(b'/usr/local/bin/agy\0--input-format\0stream-json\0')
        pooled_ba=self.controller.antigravity_mode('pool_ba',pooled['revision'])
        self.assertEqual(pooled_ba['mode'],'pool_ba')
        self.assertEqual(pooled_ba['stopped_workers'],0)
        # Pinning to B via apply_mode while worker is running writes mode without killing worker
        pinned_b=self.controller.antigravity_mode('b_first',pooled_ba['revision'],stop_workers=False)
        self.assertEqual(pinned_b['mode'],'b_first')
        self.assertFalse(pinned_b['live_swapped'])
        self.assertEqual(pinned_b['active'],'A')
        (proc/'cmdline').write_bytes(b'')
        # Missing slot refuses pool mode
        agy.slot_token('B').unlink()
        with self.assertRaises(api.ControlError) as missing:
            self.controller.antigravity_mode('pool_ab',self.controller.antigravity_status()['revision'])
        self.assertEqual(missing.exception.status,409)
        agy.slot_token('B').write_text('TOKEN_'+'B'*20)
        # HTTP route guards and happy path
        app=FastAPI(); app.include_router(api.create_router(self.controller))
        with TestClient(app) as client:
            rev=client.get('/antigravity/accounts').json()['revision']
            self.assertEqual(client.post('/antigravity/mode',json={'mode':'bad','revision':rev}).status_code,422)
            self.assertEqual(client.post('/antigravity/mode',json={'mode':'pool_ab','revision':rev,'extra':1}).status_code,422)
            self.assertEqual(client.post('/antigravity/mode',json={'mode':'pool_ab','revision':rev},headers={'Origin':'https://evil.example'}).status_code,403)
            ok=client.post('/antigravity/mode',json={'mode':'pool_ab','revision':rev})
            self.assertEqual(ok.status_code,200)
            self.assertEqual(ok.json()['mode'],'pool_ab')
            # Select A returns to pinned a_first
            back=client.post('/antigravity/select',json={'account':'A','revision':ok.json()['revision']})
            self.assertEqual(back.status_code,200)
            self.assertEqual(back.json()['mode'],'a_first')

    def test_status_reports_codex_cli_slots(self):
        slot_a=self.home/'codex-slot-a'; slot_b=self.home/'codex-slot-b'
        slot_a.mkdir(); slot_b.mkdir()
        (slot_a/'auth.json').write_text('{"tokens":"placeholder_long"}')
        self.controller.codex_cli_homes={'A':slot_a,'B':slot_b}
        st=self.controller.status()
        self.assertEqual(st['cli_slots'],{'A':{'saved':True},'B':{'saved':False}})
        (slot_b/'auth.json').write_text('{"tokens":"placeholder_long"}')
        st2=self.controller.status()
        self.assertEqual(st2['cli_slots'],{'A':{'saved':True},'B':{'saved':True}})

    def test_shared_account_resolver_codex_and_agy_modes(self):
        import shutil, subprocess
        found=shutil.which('hermes-account-resolve')
        resolver=Path(found) if found else (Path.home()/'.local'/'bin'/'hermes-account-resolve')
        if not resolver.is_file():
            self.skipTest('hermes-account-resolve not installed')
        slot_a=self.home/'codex-cli'/'A'; slot_b=self.home/'codex-cli'/'B'
        slot_a.mkdir(parents=True); slot_b.mkdir(parents=True)
        (slot_a/'auth.json').write_text('{"auth_mode":"chatgpt","tokens":{}}')
        (slot_b/'auth.json').write_text('{"auth_mode":"chatgpt","tokens":{}}')
        env=dict(os.environ)
        env.update({
            'HERMES_HOME': str(self.home),
            'HERMES_CODEX_CLI_A_HOME': str(slot_a),
            'HERMES_CODEX_CLI_B_HOME': str(slot_b),
            'HERMES_CODEX_CLI_STATE': str(self.home/'codex-cli'/'state.json'),
            'HERMES_AGY_ROOT': str(self.controller.agy.root),
            'HERMES_AGY_MODE_FILE': str(self.controller.agy.mode_file),
            'HERMES_AGY_STATE': str(self.home/'agy-state.json'),
            'HERMES_AGY_LIVE_HOME': str(self.home),
        })
        # Codex pool_ab alternates A -> B -> A and respects cooldown
        self.controller.apply_mode('pool_ab',self.controller.status()['revision'])
        r1=json.loads(subprocess.check_output([str(resolver),'codex'],env=env,text=True))
        r2=json.loads(subprocess.check_output([str(resolver),'codex'],env=env,text=True))
        r3=json.loads(subprocess.check_output([str(resolver),'codex'],env=env,text=True))
        self.assertEqual([r1['slot'],r2['slot'],r3['slot']],['A','B','A'])
        subprocess.check_call([str(resolver),'codex','--mark-cooldown','A','--cooldown-seconds','600'],env=env,stdout=subprocess.DEVNULL)
        r4=json.loads(subprocess.check_output([str(resolver),'codex'],env=env,text=True))
        self.assertEqual(r4['slot'],'B')
        # Codex exclude skips B too -> falls back only when both excluded/cooldown or errors appropriately
        r_ex=json.loads(subprocess.check_output([str(resolver),'codex','--peek','--exclude','B'],env=env,text=True))
        self.assertIn(r_ex['slot'],('A',None))
        # Antigravity pool_ba alternates B -> A -> B
        self.controller.agy.fetch=lambda home: None
        self.controller.antigravity_mode('pool_ba',self.controller.antigravity_status()['revision'])
        a1=json.loads(subprocess.check_output([str(resolver),'agy'],env=env,text=True))
        a2=json.loads(subprocess.check_output([str(resolver),'agy'],env=env,text=True))
        a3=json.loads(subprocess.check_output([str(resolver),'agy'],env=env,text=True))
        self.assertEqual([a1['slot'],a2['slot'],a3['slot']],['B','A','B'])
        self.assertTrue(Path(a1['token_path']).is_file())

    def test_codex_three_account_dynamic_strategy_and_primary(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        auth=json.loads((self.home/'auth.json').read_text())
        auth['credential_pool']['openai-codex'].append({
            'id':'c3c3c3','label':'account-c','auth_type':'oauth',
            'priority':2,'access_token':'TOK_C','refresh_token':'REF_C','last_status':'ok',
        })
        (self.home/'auth.json').write_text(json.dumps(auth))
        app=FastAPI(); app.include_router(api.create_router(self.controller))
        with TestClient(app) as client:
            st=client.get('/status').json()
            self.assertEqual([a['key'] for a in st['accounts']],['B','A','C'])
            res=client.post('/mode',json={'strategy':'round_robin','primary':'C','revision':st['revision']})
            self.assertEqual(res.status_code,200)
            body=res.json()
            self.assertEqual(body['strategy'],'round_robin')
            self.assertEqual(body['primary'],'C')
            self.assertEqual(body['mode'],'pool_c')
            res2=client.post('/mode',json={'strategy':'fill_first','primary':'C','revision':body['revision']})
            self.assertEqual(res2.status_code,200)
            self.assertEqual(res2.json()['mode'],'c_first')
            self.assertEqual(res2.json()['primary'],'C')

    def test_pending_recovery_marker_and_recover_endpoint(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app=FastAPI(); app.include_router(api.create_router(self.controller))
        with TestClient(app) as client:
            # No marker -> 404
            self.assertEqual(client.post('/recover').status_code,404)
            st=client.get('/status').json()
            self.assertFalse(st['has_pending_recovery'])
            # Simulate a crashed mid-update state with pending recovery marker
            marker=self.home/'accounts-limits.pending.json'
            marker.write_text(json.dumps({
                'old_priorities':{'a1a1a1':0,'b2b2b2':1},
                'old_strategy':'fill_first',
                'mode':'pool_ba',
                'created_at':api.now_iso(),
            }))
            st2=client.get('/status').json()
            self.assertTrue(st2['has_pending_recovery'])
            self.assertTrue(any('incomplete' in w.lower() or 'recovery' in w.lower() for w in st2['warnings']))
            rec=client.post('/recover')
            self.assertEqual(rec.status_code,200)
            self.assertFalse(marker.exists())
            self.assertFalse(rec.json()['has_pending_recovery'])

    def test_runtime_hooks_health_and_readonly_provider_pin_refusal(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app=FastAPI(); app.include_router(api.create_router(self.controller))
        with TestClient(app) as client:
            st=client.get('/status').json()
            self.assertIn('runtime_hooks',st)
            self.assertEqual(st['plugin_version'],'5.0.0')
            cat=client.get('/accounts').json()
            agy=next(p for p in cat['providers'] if p['provider']=='antigravity-subscription-directsdk')
            self.assertFalse(agy['capabilities']['pin'])
            deny=client.post('/session-binding',json={
                'session_id':'s1','stored_session_id':'s1','provider':'antigravity-subscription-directsdk','account':'A'
            })
            self.assertEqual(deny.status_code,422)
            self.assertIn('not active',deny.json()['detail'].lower())

if __name__=='__main__': unittest.main()
