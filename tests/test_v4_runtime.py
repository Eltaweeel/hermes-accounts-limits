"""Comprehensive v4 unit & integration tests for Accounts & Limits.

Covers:
- 3-row Codex principal deduplication (keeps duplicate device_code row in auth.json)
- 70/30 weighted + 5h clock-priming pool selection (runtime & CLI resolver)
- Per-chat account pinning across parallel chats + automatic failover badge state
- CredentialPool._select_unlocked monkey-patch via plugin_init.py
- /accounts and /session-binding HTTP endpoints via create_router
- Multi-account Claude discovery & failover resolution
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_DIR = ROOT / "dashboard"


def _fake_jwt(account_id: str, email: str) -> str:
    hdr = base64.urlsafe_b64encode(json.dumps({"alg": "none"}).encode()).decode().rstrip("=")
    payload = base64.urlsafe_b64encode(json.dumps({
        "sub": f"user-{account_id}",
        "https://api.openai.com/auth": {"chatgpt_account_id": account_id},
        "https://api.openai.com/profile": {"email": email},
    }).encode()).decode().rstrip("=")
    return f"{hdr}.{payload}.sig"


def _load_module(name: str, path: Path):
    existing = sys.modules.get(name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class V4RuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.hermes_home = self.home / ".hermes"
        self.hermes_home.mkdir(parents=True, exist_ok=True)
        self.old_home = os.environ.get("HERMES_HOME")
        self.old_sess_env = {k: os.environ.pop(k, None) for k in ("HERMES_SESSION_ID", "HERMES_UI_SESSION_ID", "HERMES_SESSION_KEY")}
        os.environ["HERMES_HOME"] = str(self.hermes_home)
        self.rt = _load_module("account_controls_runtime", DASHBOARD_DIR / "account_controls_runtime.py")
        self.api = _load_module("accounts_limits_plugin_api_v4_test", DASHBOARD_DIR / "plugin_api.py")

    def tearDown(self) -> None:
        for k, v in self.old_sess_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if self.old_home is None:
            os.environ.pop("HERMES_HOME", None)
        else:
            os.environ["HERMES_HOME"] = self.old_home
        self.tmp.cleanup()

    def _write_codex_env(self, *, strategy: str = "fill_first", include_duplicate: bool = True) -> None:
        tok_a = _fake_jwt("acct-aaa", "a@example.com")
        tok_b = _fake_jwt("acct-bbb", "b@example.com")
        tok_dup = _fake_jwt("acct-aaa", "a@example.com")
        rows = [
            {
                "id": "acct01",
                "label": "acct-primary",
                "auth_type": "oauth",
                "added_at": "2026-01-01T00:00:00Z",
                "priority": 0,
                "access_token": tok_a,
                "refresh_token": "REF_A",
                "last_status": "ok",
            },
            {
                "id": "acct02",
                "label": "acct-secondary",
                "auth_type": "oauth",
                "added_at": "2026-01-02T00:00:00Z",
                "priority": 1,
                "access_token": tok_b,
                "refresh_token": "REF_B",
                "last_status": "ok",
            },
        ]
        if include_duplicate:
            rows.append({
                "id": "dup001",
                "label": "device_code",
                "auth_type": "oauth",
                "priority": 2,
                "access_token": tok_dup,
                "refresh_token": "REF_DUP",
                "last_status": "ok",
            })
        auth = {
            "version": 1,
            "active_provider": "openai-codex",
            "credential_pool": {"openai-codex": rows},
        }
        (self.hermes_home / "auth.json").write_text(json.dumps(auth, indent=2), encoding="utf-8")
        (self.hermes_home / "config.yaml").write_text(
            f"credential_pool_strategies:\n  openai-codex: {strategy}\n",
            encoding="utf-8",
        )

    def test_three_row_codex_dedupe_unblocks_mode_changes_and_preserves_auth_json(self) -> None:
        self._write_codex_env(strategy="fill_first", include_duplicate=True)
        ctrl = self.api.AccountController(self.hermes_home, require_default=False)
        st = ctrl.status()
        self.assertEqual(st["api_version"], 4)
        self.assertEqual(st["pool_ratio"], [70, 30])
        self.assertEqual(len(st["accounts"]), 2)
        self.assertEqual(len(st["ignored_duplicates"]), 1)
        self.assertEqual(st["ignored_duplicates"][0]["id"], "dup001")
        self.assertEqual(st["warnings"], [])

        # Apply Pool B -> A and verify duplicate row stays untouched in auth.json
        res = ctrl.apply_mode("pool_ba", st["revision"])
        self.assertEqual(res["mode"], "pool_ba")
        self.assertEqual(res["strategy"], "round_robin")
        auth_after = json.loads((self.hermes_home / "auth.json").read_text(encoding="utf-8"))
        rows_after = auth_after["credential_pool"]["openai-codex"]
        self.assertEqual(len(rows_after), 3)
        ids = [r["id"] for r in rows_after]
        self.assertIn("dup001", ids)
        prio = {r["id"]: r["priority"] for r in rows_after}
        self.assertLess(prio["acct02"], prio["acct01"])

    def test_weighted_70_30_clock_priming_and_failover(self) -> None:
        base_now = 1_800_000_000.0
        # Turn 1 & 2: clock-prime primary (B) then secondary (A)
        k1, r1 = self.rt.select_weighted_pool_slot(
            self.hermes_home, "openai-codex", ["B", "A"], "B", now=base_now
        )
        k2, r2 = self.rt.select_weighted_pool_slot(
            self.hermes_home, "openai-codex", ["B", "A"], "B", now=base_now + 10
        )
        self.assertEqual((k1, r1), ("B", "clock_prime"))
        self.assertEqual((k2, r2), ("A", "clock_prime"))

        # Next 10 turns: exact 70/30 split (7 primary B, 3 secondary A)
        picks = []
        reasons = []
        for i in range(10):
            key, reason = self.rt.select_weighted_pool_slot(
                self.hermes_home, "openai-codex", ["B", "A"], "B", now=base_now + 20 + i
            )
            picks.append(key)
            reasons.append(reason)
        self.assertEqual(picks.count("B"), 7)
        self.assertEqual(picks.count("A"), 3)
        self.assertTrue(all(r == "weighted_70_30" for r in reasons))

        # When primary B is unhealthy, 100% fails over to A
        k_fo, r_fo = self.rt.select_weighted_pool_slot(
            self.hermes_home, "openai-codex", ["A"], "B", now=base_now + 100
        )
        self.assertEqual((k_fo, r_fo), ("A", "failover_sole"))

        # After 5+ hours, both clocks re-prime together
        k_re1, r_re1 = self.rt.select_weighted_pool_slot(
            self.hermes_home, "openai-codex", ["B", "A"], "B", now=base_now + 5 * 3600 + 60
        )
        k_re2, r_re2 = self.rt.select_weighted_pool_slot(
            self.hermes_home, "openai-codex", ["B", "A"], "B", now=base_now + 5 * 3600 + 70
        )
        self.assertEqual((k_re1, r_re1), ("B", "clock_prime"))
        self.assertEqual((k_re2, r_re2), ("A", "clock_prime"))

    def test_parallel_per_chat_pinning_and_auto_failover_via_plugin_init(self) -> None:
        self._write_codex_env(strategy="round_robin", include_duplicate=True)
        try:
            from agent import credential_pool as cp_mod
        except ImportError:
            self.skipTest("Requires hermes-agent core on PYTHONPATH")

        plugin_init = _load_module("accounts_limits_plugin_init_v4_test", ROOT / "plugin_init.py")
        plugin_init._install_hooks()

        # Pin chat-1 to A and chat-2 to B
        self.rt.set_session_binding(
            self.hermes_home,
            session_id="rt-1",
            stored_session_id="stored-1",
            provider="openai-codex",
            account="A",
        )
        self.rt.set_session_binding(
            self.hermes_home,
            session_id="rt-2",
            stored_session_id="stored-2",
            provider="openai-codex",
            account="B",
        )

        auth_rows = json.loads((self.hermes_home / "auth.json").read_text(encoding="utf-8"))["credential_pool"]["openai-codex"]
        entries = [cp_mod.PooledCredential.from_dict("openai-codex", r) for r in auth_rows]
        pool = cp_mod.CredentialPool("openai-codex", entries)
        pool._strategy = cp_mod.STRATEGY_ROUND_ROBIN
        # Parallel chats on the same pool pick their own pinned accounts simultaneously
        plugin_init._SESSION_OVERRIDE.ids = ["rt-1", "stored-1"]
        try:
            c1 = pool.select()
        finally:
            plugin_init._SESSION_OVERRIDE.ids = None

        plugin_init._SESSION_OVERRIDE.ids = ["rt-2", "stored-2"]
        try:
            c2 = pool.select()
        finally:
            plugin_init._SESSION_OVERRIDE.ids = None

        self.assertIsNotNone(c1)
        self.assertIsNotNone(c2)
        self.assertEqual(c1.id, "acct01")
        self.assertEqual(c2.id, "acct02")

        # Enter the same turn-start seam as a cached Hermes agent, not just pool.select().
        from types import SimpleNamespace
        from agent.agent_runtime_helpers import restore_primary_runtime
        from concurrent.futures import ThreadPoolExecutor
        def start_chat(session):
            moved = []
            agent = SimpleNamespace(_fallback_activated=False, _credential_pool=pool,
                                    _credential_pool_entry_id=None, session_id=session,
                                    provider='openai-codex', model='gpt-5',
                                    _swap_credential=lambda entry: moved.append(entry.id))
            restore_primary_runtime(agent)
            return moved
        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertEqual(list(executor.map(start_chat, ['stored-1', 'rt-2'])), [['acct01'], ['acct02']])

        # A legacy pin recorded the old letter, but the ID is authoritative.
        self.rt.set_session_binding(self.hermes_home, session_id='moved', provider='openai-codex',
                                    account='A', account_id='acct02')
        plugin_init._SESSION_OVERRIDE.ids = ['moved']
        try:
            self.assertEqual(getattr(pool.select(), 'id', None), 'acct02')
        finally:
            plugin_init._SESSION_OVERRIDE.ids = None
        selected = self.rt.read_session_bindings(self.hermes_home)['runtime']['moved']['openai-codex']
        self.assertEqual((selected['pinned'], selected['active']), ('B', 'B'))

        # Put canonical Account A into exhausted cooldown while duplicate shadow row dup001
        # remains 'ok' -> Chat 1 MUST skip the duplicate shadow row and auto-fail over to B!
        for entry in pool._entries:
            if entry.id == "acct01":
                entry.last_error_reset_at = time.time() + 3600
                entry.last_status_at = time.time()
                entry.last_status = cp_mod.STATUS_EXHAUSTED

        plugin_init._SESSION_OVERRIDE.ids = ["rt-1", "stored-1"]
        try:
            c1_fo = pool.select()
        finally:
            plugin_init._SESSION_OVERRIDE.ids = None

        self.assertIsNotNone(c1_fo)
        self.assertEqual(c1_fo.id, "acct02")

        store = self.rt.read_session_bindings(self.hermes_home)
        rt_info = store["runtime"].get("stored-1", {}).get("openai-codex")
        self.assertIsNotNone(rt_info)
        self.assertTrue(rt_info["failed_over"])
        self.assertEqual(rt_info["pinned"], "A")
        self.assertEqual(rt_info["active"], "B")
        self.assertIn("auto-failed over", rt_info["reason"])

        # Also verify unpinned 70/30 weighted routing through CredentialPool._select_unlocked
        for entry in pool._entries:
            entry.last_error_reset_at = None
            entry.last_status = "ok"
        self.rt.write_codex_mode(self.hermes_home, "pool_ba")
        picks = []
        plugin_init._SESSION_OVERRIDE.ids = []
        try:
            for _ in range(12):
                sel = pool.select()
                picks.append(sel.id)
        finally:
            plugin_init._SESSION_OVERRIDE.ids = None
        # First 2 prime B then A; next 10 are 7 B (acct02) and 3 A (acct01); duplicate dup001 never picked
        self.assertNotIn("dup001", picks)
        self.assertEqual(picks[:2], ["acct02", "acct01"])
        self.assertEqual(picks[2:].count("acct02"), 7)
        self.assertEqual(picks[2:].count("acct01"), 3)

    def test_cli_hermes_account_resolve_70_30_weighted_and_priming(self) -> None:
        self._write_codex_env(strategy="round_robin", include_duplicate=True)
        self.rt.write_codex_mode(self.hermes_home, "pool_ba")
        cli_a = self.home / "codex-cli-a"
        cli_b = self.home / "codex-cli-b"
        for d in (cli_a, cli_b):
            d.mkdir(parents=True, exist_ok=True)
            (d / "auth.json").write_text("{\"tokens\":{\"access_token\":\"dummy-token-value\"}}", encoding="utf-8")
        env = dict(os.environ)
        env["HERMES_HOME"] = str(self.hermes_home)
        env["HOME"] = str(self.home)
        env["HERMES_CODEX_CLI_A_HOME"] = str(cli_a)
        env["HERMES_CODEX_CLI_B_HOME"] = str(cli_b)
        import shutil
        found = shutil.which("hermes-account-resolve")
        resolver = Path(found) if found else (Path.home() / ".local" / "bin" / "hermes-account-resolve")
        if not resolver.is_file():
            self.skipTest("hermes-account-resolve not installed")
        picks = []
        for _ in range(12):
            proc = subprocess.run(
                [str(resolver), "codex"],
                env=env, capture_output=True, text=True, check=True,
            )
            out = json.loads(proc.stdout)
            picks.append(out["slot"])
        # First 2 prime B then A; next 10 are 7 B and 3 A
        self.assertEqual(picks[:2], ["B", "A"])
        self.assertEqual(picks[2:].count("B"), 7)
        self.assertEqual(picks[2:].count("A"), 3)

    def test_claude_multi_account_discovery_and_failover(self) -> None:
        old_user_home = os.environ.get("HOME")
        os.environ["HOME"] = str(self.home)
        try:
            for slot, email in (("A", "one@example.com"), ("B", "two@example.com")):
                d = self.hermes_home / "account-controls" / "claude" / "accounts" / slot
                d.mkdir(parents=True, exist_ok=True)
                (d / ".credentials.json").write_text("{\"claudeAiOauth\":{\"accessToken\":\"tok\"}}", encoding="utf-8")
                (d / ".claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": email}}), encoding="utf-8")
            accts = self.rt.discover_claude_accounts(self.hermes_home, default_claude_dir=self.home / "missing-claude")
            keys = [a["key"] for a in accts]
            self.assertEqual(keys, ["A", "B"])
            self.rt.set_session_binding(
                self.hermes_home,
                session_id="chat-c",
                provider="claude-subscription-directsdk-experimental",
                account="B",
            )
            pick1 = self.rt.resolve_claude_account_for_session(self.hermes_home, session_ids=["chat-c"])
            self.assertIsNotNone(pick1)
            self.assertEqual(pick1["key"], "B")
            self.assertFalse(pick1["failed_over"])
            # Exclude B (simulating 429) -> auto-failover to A!
            pick2 = self.rt.resolve_claude_account_for_session(
                self.hermes_home, session_ids=["chat-c"], exclude_keys={"B"}
            )
            self.assertIsNotNone(pick2)
            self.assertEqual(pick2["key"], "A")
            self.assertTrue(pick2["failed_over"])
        finally:
            if old_user_home is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = old_user_home

    def test_http_accounts_and_session_binding_endpoints(self) -> None:
        self._write_codex_env(strategy="fill_first", include_duplicate=True)
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        ctrl = self.api.AccountController(self.hermes_home, require_default=False)
        app = FastAPI()
        app.include_router(self.api.create_router(ctrl), prefix="/api/plugins/accounts-limits")
        client = TestClient(app)

        r1 = client.get("/api/plugins/accounts-limits/accounts")
        self.assertEqual(r1.status_code, 200)
        body = r1.json()
        self.assertEqual(body["api_version"], 4)
        self.assertEqual(body["pool_ratio"], [70, 30])
        prov_ids = [p["provider"] for p in body["providers"]]
        self.assertIn("openai-codex", prov_ids)

        r2 = client.post("/api/plugins/accounts-limits/session-binding", json={
            "session_id": "rt-99",
            "stored_session_id": "stored-99",
            "provider": "openai-codex",
            "account": "B",
        })
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()["account"], "B")
        binding = self.rt.get_session_binding(self.hermes_home, ["rt-99", "stored-99"], "openai-codex")
        self.assertIsNotNone(binding)
        self.assertEqual(binding["account"], "B")

        # GET /session-binding returns the pinned provider for that session
        r_get = client.get("/api/plugins/accounts-limits/session-binding", params={"stored_session_id": "stored-99"})
        self.assertEqual(r_get.status_code, 200)
        self.assertEqual(r_get.json()["session"]["providers"]["openai-codex"], "B")

        # Clear back to Auto
        r3 = client.post("/api/plugins/accounts-limits/session-binding", json={
            "session_id": "rt-99",
            "stored_session_id": "stored-99",
            "provider": "openai-codex",
            "account": None,
        })
        self.assertEqual(r3.status_code, 200)
        self.assertIsNone(
            self.rt.get_session_binding(self.hermes_home, ["rt-99", "stored-99"], "openai-codex")
        )

    def test_v42_stable_id_pin_survives_slot_relettering_and_write_dedupe(self) -> None:
        self._write_codex_env(strategy="fill_first", include_duplicate=False)
        # Pin chat to account A (id=acct01)
        self.rt.set_session_binding(
            self.hermes_home,
            session_id="rt-stable",
            stored_session_id="stored-stable",
            provider="openai-codex",
            account="A",
            account_id="acct01",
        )
        binding = self.rt.get_session_binding(self.hermes_home, ["stored-stable"], "openai-codex")
        self.assertIsNotNone(binding)
        self.assertEqual(binding["account"], "A")
        self.assertEqual(binding["account_id"], "acct01")

        # Record identical session runtime twice -> second write is deduplicated (file mtime unchanged)
        self.rt.record_session_runtime(
            self.hermes_home, session_ids=['stored-stable'], provider='openai-codex',
            pinned='A', active='A', failed_over=False, reason=None,
        )
        sb_path = self.hermes_home / "account-controls" / "session-bindings.json"
        mtime1 = sb_path.stat().st_mtime_ns
        time.sleep(0.02)
        self.rt.record_session_runtime(
            self.hermes_home, session_ids=['stored-stable'], provider='openai-codex',
            pinned='A', active='A', failed_over=False, reason=None,
        )
        mtime2 = sb_path.stat().st_mtime_ns
        self.assertEqual(mtime1, mtime2)

    def test_existing_id_pin_tracks_slot_not_old_letter(self):
        self._write_codex_env(include_duplicate=False)
        ctrl = self.api.AccountController(self.hermes_home, require_default=False)
        self.rt.set_session_binding(self.hermes_home, session_id='chat', provider='openai-codex',
                                    account='A', account_id='acct02')
        self.rt.record_session_runtime(self.hermes_home, session_ids=['chat'], provider='openai-codex',
                                       pinned='A', active='A', active_label='acct-secondary', failed_over=False)
        path = self.hermes_home / 'account-controls' / 'session-bindings.json'
        before = path.read_bytes()
        for view in (ctrl.get_session_bindings(session_id='chat'), ctrl.accounts_catalog()):
            self.assertEqual(view['bindings']['chat']['providers']['openai-codex'], 'B')
            self.assertNotIn('openai-codex', view['runtime'].get('chat', {}))
        self.assertEqual(path.read_bytes(), before)

    def test_slot_change_invalidates_routing_revision(self):
        from unittest.mock import patch
        self._write_codex_env(include_duplicate=False)
        ctrl = self.api.AccountController(self.hermes_home, require_default=False)
        previous = ctrl.status()['revision']
        with patch.dict(os.environ, {'HERMES_ACCOUNT_SLOT_MAP': '{"acct-primary":"B","acct-secondary":"A"}'}):
            self.assertNotEqual(ctrl.status()['revision'], previous)
            with self.assertRaises(self.api.ControlError) as err:
                ctrl.apply_mode('a_first', previous)
            self.assertEqual(err.exception.status, 409)

    def test_v42_portable_file_lock_and_canonical_runtime_module(self) -> None:
        lock_target = self.hermes_home / "account-controls" / "lock-test.json"
        with self.rt.portable_file_lock(lock_target, timeout=2.0):
            self.assertTrue((lock_target.parent / f"{lock_target.name}.lock").exists())
        plugin_init = _load_module("accounts_limits_plugin_init_v42_canon", ROOT / "plugin_init.py")
        loaded = plugin_init._load_runtime()
        self.assertIsNotNone(loaded)
        self.assertIn("accounts_limits._runtime", sys.modules)


if __name__ == "__main__":
    unittest.main()
