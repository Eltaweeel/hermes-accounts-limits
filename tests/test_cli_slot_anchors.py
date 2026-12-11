"""Slot letters anchored to native Codex CLI slots (v5.1.0).

A delegated "Slot B" job, a chat pinned to "B" and the dashboard "B" card must all
name the same real account, regardless of pool priority order or row ids.
"""
from __future__ import annotations

import base64
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
DASH = ROOT / 'dashboard'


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


def _jwt(account_id: str, sub: str) -> str:
    def enc(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip('=')
    claims = {'sub': sub, 'https://api.openai.com/auth': {'chatgpt_account_id': account_id}}
    return f"{enc({'alg': 'none'})}.{enc(claims)}.sig"


TOK_MAIN = _jwt('acct-main', 'user-main')
TOK_SECOND = _jwt('acct-second', 'user-second')
P_MAIN = ('acct-main', 'user-main')
P_SECOND = ('acct-second', 'user-second')


def _rows(second_first: bool = True):
    # Row ids chosen so plain (added_at, id) ordering would letter the *second*
    # account "A" -- the exact mislabel seen when a CLI slot-B account sorts first.
    second = {'id': '3ab5a5', 'label': 'second-acct', 'access_token': TOK_SECOND, 'priority': 0 if second_first else 1}
    main = {'id': '9e27d3', 'label': 'main-acct', 'access_token': TOK_MAIN, 'priority': 1 if second_first else 0}
    dup = {'id': 'b71615', 'label': 'device_code', 'access_token': TOK_MAIN, 'priority': 100}
    return [second, main, dup]


def _keys(deduped):
    return {item['row']['label']: (item['key'], item['slot_source']) for item in deduped['canonical']}


class SlotAnchorTests(unittest.TestCase):
    def setUp(self):
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        for var in ('HERMES_ACCOUNT_SLOT_MAP', 'HERMES_ACCOUNT_CLI_ANCHORS'):
            os.environ.pop(var, None)
        RT._CLI_PRINCIPAL_CACHE.clear()

    def tearDown(self):
        self._env.stop()

    def test_without_anchors_falls_back_to_stable_id_order(self):
        got = _keys(RT.dedupe_codex_rows(_rows(), slot_anchors={}))
        self.assertEqual(got['second-acct'], ('A', 'stable_order'))
        self.assertEqual(got['main-acct'], ('B', 'stable_order'))

    def test_cli_anchors_fix_letters_to_real_accounts(self):
        anchors = {'A': P_MAIN, 'B': P_SECOND}
        got = _keys(RT.dedupe_codex_rows(_rows(), slot_anchors=anchors))
        self.assertEqual(got['main-acct'], ('A', 'codex_cli'))
        self.assertEqual(got['second-acct'], ('B', 'codex_cli'))

    def test_priority_swap_never_relabels_anchored_accounts(self):
        anchors = {'A': P_MAIN, 'B': P_SECOND}
        for second_first in (True, False):
            deduped = RT.dedupe_codex_rows(_rows(second_first), slot_anchors=anchors)
            got = _keys(deduped)
            self.assertEqual(got['main-acct'][0], 'A')
            self.assertEqual(got['second-acct'][0], 'B')
            # canonical list is still priority-ordered for routing
            first_label = deduped['canonical'][0]['row']['label']
            self.assertEqual(first_label, 'second-acct' if second_first else 'main-acct')

    def test_duplicate_rows_follow_their_anchored_principal(self):
        deduped = RT.dedupe_codex_rows(_rows(), slot_anchors={'A': P_MAIN, 'B': P_SECOND})
        self.assertEqual(deduped['id_to_key']['b71615'], 'A')
        self.assertEqual(deduped['id_to_key']['9e27d3'], 'A')
        self.assertEqual(deduped['id_to_key']['3ab5a5'], 'B')

    def test_explicit_label_map_beats_cli_anchor(self):
        os.environ['HERMES_ACCOUNT_SLOT_MAP'] = json.dumps({'second-acct': 'A'})
        got = _keys(RT.dedupe_codex_rows(_rows(), slot_anchors={'A': P_MAIN, 'B': P_SECOND}))
        self.assertEqual(got['second-acct'], ('A', 'label_map'))
        # main's anchor letter A is taken by the explicit map, so it gets the next free letter
        self.assertEqual(got['main-acct'][1], 'stable_order')
        self.assertNotEqual(got['main-acct'][0], 'A')

    def test_primary_letter_resolves_to_anchored_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            RT.write_codex_mode(tmp, 'b_first', ratio=[70, 30])
            deduped = RT.dedupe_codex_rows(_rows(), slot_anchors={'A': P_MAIN, 'B': P_SECOND})
            self.assertEqual(RT.resolve_codex_primary_id(tmp, deduped), '3ab5a5')

    def test_cli_slot_principals_reads_homes_and_drops_ambiguous(self):
        with tempfile.TemporaryDirectory() as tmp:
            homes = {}
            for letter, tok in (('A', TOK_MAIN), ('B', TOK_SECOND), ('C', TOK_SECOND), ('D', 'not-a-jwt')):
                d = Path(tmp) / letter
                d.mkdir()
                (d / 'auth.json').write_text(json.dumps({'tokens': {'access_token': tok}}))
                homes[letter] = d
            homes['E'] = Path(tmp) / 'missing'
            got = RT.codex_cli_slot_principals(homes=homes)
            self.assertEqual(got, {'A': P_MAIN})  # B/C share a principal -> ambiguous, dropped
            os.environ['HERMES_ACCOUNT_CLI_ANCHORS'] = '0'
            self.assertEqual(RT.codex_cli_slot_principals(homes=homes), {})

    def test_cli_slot_homes_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / 'account-controls' / 'codex-cli'
            (base / 'B').mkdir(parents=True)
            (base / 'C').mkdir()
            (base / 'notes').mkdir()
            os.environ.pop('HERMES_CODEX_CLI_A_HOME', None)
            os.environ.pop('HERMES_CODEX_CLI_B_HOME', None)
            homes = RT.codex_cli_slot_homes(tmp)
            self.assertEqual(set(homes), {'A', 'B', 'C'})
            self.assertEqual(homes['A'], Path.home() / '.codex')
            self.assertEqual(homes['B'], base / 'B')


if __name__ == '__main__':
    unittest.main()
