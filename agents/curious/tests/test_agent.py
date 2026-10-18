"""Tests for Curious: gap scanning, seeking, learning, routing, federation.

    python3 agents/curious/tests/test_agent.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

DIR = Path(__file__).resolve().parent
AGENT_DIR = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[3]
for path in (str(REPO / "kit"), str(AGENT_DIR), str(DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

import agent  # noqa: E402
import curious as cur  # noqa: E402
import federation as fed  # noqa: E402

FAKE_SIBLING = r"""
import sys, json
def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n"); sys.stdout.flush()
def recv():
    return json.loads(sys.stdin.readline())
req = recv()
send({"jsonrpc":"2.0","id":req["id"],"result":{"protocolVersion":1,"agentCapabilities":{},
      "authMethods":[],"agentInfo":{"name":"fake-sibling","title":"Fake","version":"1.0.0"}}})
while True:
    try:
        req = recv()
    except Exception:
        break
    method = req.get("method", "")
    if method == "session/new":
        send({"jsonrpc":"2.0","id":req["id"],"result":{"sessionId":"fake-session","modes":[]}})
    elif method == "session/prompt":
        text = "".join(b.get("text","") for b in req.get("params",{}).get("prompt",[]))
        send({"jsonrpc":"2.0","method":"session/update","params":{"update":{
            "sessionUpdate":"agent_message_chunk","content":{"type":"text",
            "text":"FAKE ANSWER for %r\n" % text}}}})
        send({"jsonrpc":"2.0","id":req["id"],"result":{"stopReason":"end-turn"}})
    elif method in ("session/cancel", "session/load"):
        continue
    else:
        send({"jsonrpc":"2.0","id":req.get("id"),"error":{"code":-32601,"message":"unhandled"}})
"""


class ScanTests(unittest.TestCase):
    def test_scan_detects_missing_readme(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.py").write_text("print('hi')")
            gaps = cur.scan_gaps(str(root))
            kinds = [g["kind"] for g in gaps]
            self.assertIn("missing_doc", kinds)

    def test_scan_detects_missing_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.py").write_text("print('hi')")
            (root / "README.md").write_text("# Proj\n")
            gaps = cur.scan_gaps(str(root))
            kinds = [g["kind"] for g in gaps]
            self.assertIn("missing_tests", kinds)

    def test_scan_detects_unfamiliar_ext(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data.xyz").write_text("data")
            (root / "README.md").write_text("# Proj\n")
            gaps = cur.scan_gaps(str(root))
            kinds = [g["kind"] for g in gaps]
            self.assertIn("unfamiliar", kinds)

    def test_scan_detects_undocumented_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "mod.py").write_text("def foo():\n    pass\n")
            (root / "README.md").write_text("# Proj\n")
            (root / "tests").mkdir()
            gaps = cur.scan_gaps(str(root))
            kinds = [g["kind"] for g in gaps]
            self.assertIn("undocumented", kinds)

    def test_scan_detects_unknown_deps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "package.json").write_text(json.dumps({
                "name": "p", "dependencies": {f"dep{i}": "1.0" for i in range(15)}}))
            (root / "README.md").write_text("# Proj\n")
            gaps = cur.scan_gaps(str(root))
            kinds = [g["kind"] for g in gaps]
            self.assertIn("unknown_dep", kinds)

    def test_scan_clean_repo_has_fewer_gaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Proj\n")
            (root / "main.py").write_text('"""Module doc."""\n')
            (root / "tests").mkdir()
            (root / "tests" / "test_main.py").write_text("def test_x(): pass\n")
            gaps = cur.scan_gaps(str(root))
            kinds = [g["kind"] for g in gaps]
            self.assertNotIn("missing_doc", kinds)
            self.assertNotIn("missing_tests", kinds)

    def test_render_gaps_empty(self):
        text = cur.render_gaps([])
        self.assertIn("no gaps found", text)

    def test_render_gaps_lists(self):
        gaps = [{"kind": "missing_doc", "target": "/tmp", "question": "what does this do?", "priority": 3}]
        text = cur.render_gaps(gaps)
        self.assertIn("missing_doc", text)
        self.assertIn("what does this do?", text)


class SeekTests(unittest.TestCase):
    def test_seek_file_reads_docstring(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "mod.py"
            p.write_text('"""This module does X."""\ndef foo(): pass\n')
            result = cur.seek_file(str(p))
            self.assertIsNotNone(result)
            self.assertIn("This module does X", result["fact"])
            self.assertEqual(result["source"], str(p))

    def test_seek_file_missing(self):
        result = cur.seek_file("/no/such/file.py")
        self.assertIsNone(result)

    def test_render_known_empty(self):
        text = cur.render_known([])
        self.assertIn("nothing learned yet", text)

    def test_render_known_lists(self):
        learned = [{"fact": "does X", "source": "mod.py"}]
        text = cur.render_known(learned)
        self.assertIn("does X", text)
        self.assertIn("mod.py", text)


class RouteTests(unittest.TestCase):
    def test_help_and_status(self):
        self.assertEqual(agent.route("help")[0], "help")
        self.assertEqual(agent.route("")[0], "help")
        self.assertEqual(agent.route("status")[0], "status")
        self.assertEqual(agent.route("what do I know")[0], "status")

    def test_scan_gaps_seek_learn(self):
        self.assertEqual(agent.route("scan ."), ("scan", {"path": "."}))
        self.assertEqual(agent.route("scan /tmp/proj"), ("scan", {"path": "/tmp/proj"}))
        self.assertEqual(agent.route("gaps")[0], "gaps")
        self.assertEqual(agent.route("seek mod.py"), ("seek", {"target": "mod.py"}))
        self.assertEqual(agent.route("learn it does X"), ("learn", {"fact": "it does X"}))

    def test_ask_sibling(self):
        self.assertEqual(agent.route("ask tides: what are the tides?"),
                         ("ask", {"agent": "tides", "question": "what are the tides?"}))
        self.assertEqual(agent.route("tell me a joke")[0], "help")


class ClientChildTests(unittest.TestCase):
    def _client(self, tmp):
        from acp_kit import AcpClient
        return AcpClient(command=[sys.executable, str(AGENT_DIR / "agent.py")],
                         permission="allow-once", fs_root=tmp, stderr=subprocess.DEVNULL)

    def test_help(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = self._client(tmp)
            with c:
                c.initialize()
                sid = c.new_session(cwd=tmp)
                turn = c.prompt("help", session_id=sid)
                self.assertEqual(turn["stopReason"], "end_turn")
                self.assertIn("Curious", turn["text"])
                self.assertIn("scan", turn["text"])

    def test_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "main.py").write_text("print('hi')")
            c = self._client(tmp)
            with c:
                c.initialize()
                sid = c.new_session(cwd=tmp)
                turn = c.prompt("scan .", session_id=sid)
                self.assertEqual(turn["stopReason"], "end_turn")
                self.assertIn("knowledge gap", turn["text"])
                self.assertIn("missing_doc", turn["text"])

    def test_seek(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "mod.py").write_text('"""Does X."""\n')
            c = self._client(tmp)
            with c:
                c.initialize()
                sid = c.new_session(cwd=tmp)
                turn = c.prompt("seek mod.py", session_id=sid)
                self.assertEqual(turn["stopReason"], "end_turn")
                self.assertIn("learned:", turn["text"])
                self.assertIn("Does X", turn["text"])

    def test_seek_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = self._client(tmp)
            with c:
                c.initialize()
                sid = c.new_session(cwd=tmp)
                turn = c.prompt("seek nope.py", session_id=sid)
                self.assertEqual(turn["stopReason"], "end_turn")
                self.assertIn("could not find", turn["text"])

    def test_learn_and_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = self._client(tmp)
            with c:
                c.initialize()
                sid = c.new_session(cwd=tmp)
                c.prompt("learn it does X", session_id=sid)
                turn = c.prompt("status", session_id=sid)
                self.assertIn("learned 1 fact", turn["text"])
                self.assertIn("it does X", turn["text"])

    def test_gaps_after_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "main.py").write_text("print('hi')")
            c = self._client(tmp)
            with c:
                c.initialize()
                sid = c.new_session(cwd=tmp)
                c.prompt("scan .", session_id=sid)
                turn = c.prompt("gaps", session_id=sid)
                self.assertIn("knowledge gap", turn["text"])

    def test_gaps_before_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = self._client(tmp)
            with c:
                c.initialize()
                sid = c.new_session(cwd=tmp)
                turn = c.prompt("gaps", session_id=sid)
                self.assertIn("no scan run yet", turn["text"])

    def test_ask_sibling(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = None
            fake_path = Path(tmp) / "fake_sibling.py"
            fake_path.write_text(FAKE_SIBLING)
            old = os.environ.get("POLYMATH_FAKE_SIBLING")
            os.environ["POLYMATH_FAKE_SIBLING"] = str(fake_path)
            try:
                c = self._client(tmp)
                with c:
                    c.initialize()
                    sid = c.new_session(cwd=tmp)
                    turn = c.prompt("ask air: how is the air?", session_id=sid)
            finally:
                if old is None:
                    os.environ.pop("POLYMATH_FAKE_SIBLING", None)
                else:
                    os.environ["POLYMATH_FAKE_SIBLING"] = old
            self.assertEqual(turn["stopReason"], "end_turn")
            self.assertIn("FAKE ANSWER", turn["text"])
            self.assertIn("learned", turn["text"])


class FederationChildTests(unittest.TestCase):
    def _with_fake(self, tmp):
        old = os.environ.get("POLYMATH_FAKE_SIBLING")
        os.environ["POLYMATH_FAKE_SIBLING"] = str(Path(tmp) / "fake_sibling.py")
        (Path(tmp) / "fake_sibling.py").write_text(FAKE_SIBLING)
        return old

    def _without_fake(self, old):
        if old is None:
            os.environ.pop("POLYMATH_FAKE_SIBLING", None)
        else:
            os.environ["POLYMATH_FAKE_SIBLING"] = old

    def test_real_child_spawn_and_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = self._with_fake(tmp)
            try:
                turn = fed.run_sibling("air", "Denver")
            finally:
                self._without_fake(old)
            self.assertTrue(turn.ok, turn.error)
            self.assertIn("FAKE ANSWER", turn.text)

    def test_unconfigured_home_is_honest(self):
        old = os.environ.pop("POLYMATH_FAKE_SIBLING", None)
        home = os.environ.pop("AWESOME_SERVERS_HOME", None)
        try:
            turn = fed.run_sibling("air", "Denver")
        finally:
            if old is not None:
                os.environ["POLYMATH_FAKE_SIBLING"] = old
            if home is not None:
                os.environ["AWESOME_SERVERS_HOME"] = home
        self.assertFalse(turn.ok)
        self.assertIn("AWESOME_SERVERS_HOME", turn.error)


if __name__ == "__main__":
    unittest.main()
