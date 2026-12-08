"""Native mount + auth + request-scope seam; synthetic homes, no network listener."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT=Path(__file__).resolve().parents[1]
try:
    import hermes_cli.web_server as _hermes_ws  # noqa: F401
    import hermes_constants as _hermes_const  # noqa: F401
    _HAS_HERMES_CORE = True
except ImportError:
    _HAS_HERMES_CORE = False

@unittest.skipUnless(_HAS_HERMES_CORE, 'Requires hermes-agent core on PYTHONPATH')
class NativeMountTests(unittest.TestCase):
    def test_native_mount_and_session_auth_cover_status_and_mode(self):
        with tempfile.TemporaryDirectory() as temporary:
            home=Path(temporary)
            (home/'config.yaml').write_text('credential_pool_strategies:\n  openai-codex: round_robin\nplugins:\n  enabled: [accounts-limits]\n')
            rows=[dict(id='a',label='acct-primary',priority=1,access_token='fixture-a'),dict(id='b',label='acct-secondary',priority=0,access_token='fixture-b')]
            (home/'auth.json').write_text(json.dumps({'version':1,'credential_pool':{'openai-codex':rows}}))
            with patch.dict(os.environ,{'HERMES_HOME':str(home)}),patch('hermes_constants.get_default_hermes_root',return_value=home):
                from hermes_cli import web_server as ws
                from hermes_cli import web_server_dashboard as dashboard
                from hermes_cli import web_server_profiles as profiles
                app=FastAPI()
                app.middleware('http')(ws.auth_middleware)
                plugin={'name':'accounts-limits','source':'user','_dir':str(ROOT/'dashboard'),'_api_file':'plugin_api.py'}
                with patch.object(profiles,'get_process_hermes_home',return_value=home),patch('hermes_cli.plugin_isolation.isolation_mode',return_value='in_process'),patch.object(ws,'_SESSION_TOKEN','fixture-session-token'):
                    self.assertFalse(dashboard._mount_one_plugin_api(app,plugin,set(),set()))
                    self.assertTrue(dashboard._mount_one_plugin_api(app,plugin,{'accounts-limits'},set()))
                    with TestClient(app) as client:
                        path='/api/plugins/accounts-limits'
                        self.assertEqual(client.get(path+'/status').status_code,401)
                        headers={'X-Hermes-Session-Token':'fixture-session-token'}
                        result=client.get(path+'/status',headers=headers)
                        self.assertEqual(result.status_code,200,result.text)
                        self.assertEqual(result.json()['profile'],'default')
                        revision=result.json()['revision']
                        body={'mode':'a_first','revision':revision}
                        self.assertEqual(client.post(path+'/mode',json=body).status_code,401)
                        self.assertEqual(client.post(path+'/mode',headers={**headers,'Origin':'https://foreign.invalid'},json=body).status_code,403)
                        saved=client.post(path+'/mode',headers=headers,json=body)
                        self.assertEqual(saved.status_code,200,saved.text)
                        self.assertEqual(client.get(path+'/status',headers=headers).json()['mode'],'a_first')
                        # Native profile resolver rejects a nonexistent profile before
                        # plugin handler execution; it correctly returns404, not403.
                        self.assertEqual(client.get(path+'/status?profile=other',headers=headers).status_code,404)

if __name__=='__main__': unittest.main()
