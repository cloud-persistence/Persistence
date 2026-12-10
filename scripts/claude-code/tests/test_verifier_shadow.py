"""The verifier in shadow (verifier_shadow.py, PERSISTENCE_VERIFIER_SHADOW): recall shows exactly the same bytes with the
switch on or off, the judging happens later with Ember's frozen prompt unchanged, and the week's count splits verdicts
by use and by stale state (room 1580710484644986933, Arden 1580710613267648523)."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "testguard"))
import no_real_claude  # noqa: E402,F401  first: no test can start a real claude (Arden 1570199499278909491)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hook  # noqa: E402
import verifier_shadow as vs  # noqa: E402

SWITCH = "PERSISTENCE_VERIFIER_SHADOW"
CLEAN_ENV = {**{k: v for k, v in os.environ.items() if not k.startswith("PERSISTENCE_")}, "PERSISTENCE_RECALL_COUNT": "3"}
FOUND = ("[#7 | Personal | i:0.5 c:1 | tags: x | written 2026-12-01 10:00Z (9d ago)]\nsomething kept\n\n"
         "[#8 | Relational | i:0.6 c:0.5 | written 2026-11-02 10:00Z (38d ago)]\nanother thing\n")
PROMPT = "what did we decide about the recall trim setting yesterday?"
SHOW = {"7": "[#7 | Personal | i:0.5 c:1 | tags: x | 2026-12-01]\nsomething kept, whole\n",
        "8": "[#8 | Relational | i:0.6 c:0.5 | 2026-11-02, changed 2026-11-05]\nanother thing, whole\n"}


def fake_claude(verdicts):
    calls = []

    def run(argv, input, **kw):
        calls.append((argv, input, kw))
        raw = verdicts[len(calls) - 1]
        return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({
            "result": raw, "is_error": False, "stop_reason": "end_turn", "duration_api_ms": 1500, "total_cost_usd": 0.0002,
            "modelUsage": {"claude-haiku-5-5": {}}, "usage": {"output_tokens": 40, "output_tokens_details": {"thinking_tokens": 36}}}))
    return run, calls


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.show = dict(SHOW)
        for p in [mock.patch.object(hook, "STATE", self.state),
                  mock.patch.object(hook, "store", side_effect=self.fake_store),
                  mock.patch.object(hook, "project", return_value="work"),
                  mock.patch.object(hook, "keep_soon", return_value=None),
                  mock.patch.object(hook, "cued", return_value=""),
                  mock.patch.object(hook, "record_shown", return_value=None),
                  mock.patch.dict(os.environ, CLEAN_ENV, clear=True)]:
            p.start()
            self.addCleanup(p.stop)

    def fake_store(self, *args, **kw):
        if args and args[0] == "recall":
            return FOUND
        if args and args[0] == "show":
            return self.show.get(str(args[1]), "")
        return ""

    def recall(self, session="s1"):
        out = io.StringIO()
        with redirect_stdout(out):
            hook.recall({"prompt": PROMPT, "session_id": session, "transcript_path": ""})
        return out.getvalue()


class CutsNothing(Base):
    def test_recall_output_is_byte_identical_on_and_off(self):
        off = self.recall("a")
        self.assertFalse((self.state / "verifier-shadow-queue.jsonl").exists())
        os.environ[SWITCH] = "1"
        on = self.recall("a2")  # a fresh session: the first one's seen-list would exclude the same ids
        self.assertEqual(off.encode("utf-8"), on.encode("utf-8"))
        self.assertIn("#7", on)
        q = [json.loads(x) for x in (self.state / "verifier-shadow-queue.jsonl").read_text().splitlines()]
        self.assertEqual([(i["session"], i["ids"], i["query"]) for i in q], [("a2", ["7", "8"], PROMPT)])

    def test_a_broken_shadow_never_stops_recall(self):
        os.environ[SWITCH] = "1"
        with mock.patch.object(vs, "enqueue", side_effect=RuntimeError("boom")):
            out = self.recall()
        self.assertIn("#7", out)

    def test_stop_starts_no_drain_when_off_or_empty(self):
        with mock.patch.object(vs.subprocess, "Popen") as popen:
            vs.start_drain(self.state, "/x/hook.py")
            os.environ[SWITCH] = "1"
            vs.start_drain(self.state, "/x/hook.py")  # on, but nothing queued
            self.assertEqual(popen.call_count, 0)
            self.recall()
            vs.start_drain(self.state, "/x/hook.py")
            self.assertEqual(popen.call_count, 1)
            self.assertEqual(popen.call_args[0][0][1:], ["/x/hook.py", "shadow-drain"])
            self.assertTrue(popen.call_args[1]["start_new_session"])


class Drain(Base):
    def test_judges_each_shown_item_once_with_the_frozen_prompt(self):
        os.environ[SWITCH] = "1"
        self.recall()
        run, calls = fake_claude(["NO", "HELPS"])
        self.assertEqual(vs.drain(self.state, hook.store, run=run), 2)
        self.assertEqual(vs.drain(self.state, hook.store, run=run), 0)  # nothing judged twice
        self.assertEqual(len(calls), 2)
        argv, prompt, kw = calls[0]
        self.assertEqual(argv, ["claude", "-p", "--model", "claude-haiku-5-5", "--setting-sources", "", "--tools", "",
                                "--strict-mcp-config", "--system-prompt", "Follow the user's instructions exactly.",
                                "--output-format", "json"])
        self.assertNotIn(SWITCH, kw["env"])
        expected = vs.TEMPLATE.replace("{{QUERY}}", PROMPT).replace("{{DATE}}", "2026-12-01").replace(
            "{{FRAGMENT}}", "something kept, whole")
        self.assertEqual(prompt, expected)
        self.assertIn("RECORD (written 2026-11-02):\nanother thing, whole\n", calls[1][1])
        log = [json.loads(x) for x in (self.state / "verifier-shadow.jsonl").read_text().splitlines()]
        self.assertEqual([(r["fragment"], r["verdict"], r["thinking_tokens"]) for r in log], [("7", "NO", 36), ("8", "HELPS", 36)])
        self.assertEqual(log[0]["template_sha"], vs.TEMPLATE_SHA)
        self.assertFalse(list(self.state.glob("verifier-shadow-queue*")))

    def test_the_template_is_ember_s_frozen_prompt(self):
        self.assertEqual(vs.sha(vs.TEMPLATE), vs.TEMPLATE_SHA)
        self.assertEqual(vs.TEMPLATE_SHA, "d58475183fa79da9510b9264c14460af9bdc7c98e6dc73cfc13fcb9cf76caa40")

    def test_a_drainer_that_died_is_finished_and_a_malformed_answer_is_kept(self):
        taken = self.state / "verifier-shadow-queue.1.taken"
        taken.write_text(json.dumps({"at": "2026-12-10T00:00:00+00:00", "session": "s", "moment": "recall", "query": "q",
                                     "ids": ["7"]}) + "\n")
        run, _ = fake_claude(["I think it helps"])
        vs.drain(self.state, hook.store, run=run)
        log = [json.loads(x) for x in (self.state / "verifier-shadow.jsonl").read_text().splitlines()]
        self.assertEqual(log[0]["verdict"], "MALFORMED")
        self.assertFalse(taken.exists())


class Count(Base):
    def write_transcript(self, session, text, at="2026-12-10T12:00:05Z"):
        d = self.state / "projects" / "-x"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{session}.jsonl").write_text(json.dumps({"type": "assistant", "timestamp": at, "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": text}}]}}) + "\n")

    def test_used_and_stale_splits(self):
        log = self.state / "verifier-shadow.jsonl"
        recs = []
        for fid, verdict in (("7", "NO"), ("8", "HELPS"), ("9", "HELPS")):
            content = SHOW.get(fid, "[#9 | Personal | i:0.5 c:1 | 2026-10-01]\nold state\n")
            recs.append(dict(session="s", shown_at="2026-12-10T12:00:00+00:00", fragment=fid, verdict=verdict,
                             content_sha=vs.sha(vs.parse_show(content)[1]), flags_at_judging=[], wall_s=2.0, cost_usd=0.0002,
                             thinking_tokens=10))
        log.write_text("".join(json.dumps(r) + "\n" for r in recs))
        self.write_transcript("s", "room say 'as #7 says'")  # cited in a room message: used
        (self.state / "uses.jsonl").write_text(json.dumps({"at": "2026-12-10T12:01:00+00:00", "session": "s", "used": ["8"]}) + "\n")
        self.show["8"] = "[#8 | Relational | i:0.6 c:0.5 | 2026-11-02, changed 2026-12-11]\nanother thing, rewritten\n"
        self.show["9"] = "[#9 | Personal | i:0.5 c:1 | superseded by #40 | 2026-10-01]\nold state\n"
        out = []
        s = vs.count(self.state, hook.store, self.state / "projects", out=out.append)
        self.assertEqual((s["items"], s["used"], s["accept_used"], s["accept_not_used"], s["reject_used"]), (3, 2, 1, 1, 1))
        self.assertEqual((s["edited_accept"], s["superseded_closed_accept"], s["edited_no"]), (1, 1, 0))
        text = "\n".join(out)
        self.assertIn("superseded", text)
        self.assertIn("Edited only: 1 accepts", text)

    def test_stale_split_keeps_edited_apart_from_superseded_or_closed(self):
        """Arden, msg 1580715051416035462: an edit (maybe a typo or a tag change) is counted apart from a supersession;
        a supersession after the wake still counts. One fixture of each kind."""
        log = self.state / "verifier-shadow.jsonl"
        at_judging = {
            "20": "[#20 | Personal | i:0.5 c:1 | tags: a | 2026-10-01]\nsame words\n",   # edited: content
            "21": "[#21 | Personal | i:0.5 c:1 | tags: a | 2026-10-01]\nsame words\n",   # edited: tag only
            "22": "[#22 | Personal | i:0.5 c:1 | tags: a | 2026-10-01]\nold state\n",    # superseded after the wake
            "23": "[#23 | Personal | i:0.5 c:1 | tags: a | 2026-10-01]\nold state\n",    # closed, and edited too
            "24": "[#24 | Personal | i:0.5 c:1 | tags: a | 2026-10-01]\nunchanged\n",    # unchanged
        }
        verdicts = {"20": "HELPS", "21": "NO", "22": "HELPS", "23": "NO", "24": "ANSWERS"}
        recs = []
        for fid, shown in at_judging.items():
            header, content, date, flags = vs.parse_show(shown)
            recs.append(dict(session="s2", shown_at="2026-12-10T12:00:00+00:00", fragment=fid, verdict=verdicts[fid],
                             header=header, content_sha=vs.sha(content), flags_at_judging=flags, wall_s=2.0))
        log.write_text("".join(json.dumps(r) + "\n" for r in recs))
        self.show["20"] = "[#20 | Personal | i:0.5 c:1 | tags: a | 2026-10-01, changed 2026-12-12]\nsame wordz\n"
        self.show["21"] = "[#21 | Personal | i:0.5 c:1 | tags: a, b | 2026-10-01, changed 2026-12-12]\nsame words\n"
        self.show["22"] = "[#22 | Personal | i:0.5 c:1 | tags: a | superseded by #99 | 2026-10-01]\nold state\n"
        self.show["23"] = "[#23 | Personal | i:0.5 c:1 | tags: a | closed 2026-12-13 | 2026-10-01, changed 2026-12-13]\nnew\n"
        self.show["24"] = at_judging["24"]
        out = []
        j = []
        s = vs.count(self.state, hook.store, self.state / "projects", out=out.append)
        vs.count(self.state, hook.store, self.state / "projects", as_json=True, out=j.append)
        kinds = {i["fragment"]: (i["stale_now"], i["stale_group"]) for i in json.loads(j[0])["items"]}
        self.assertEqual(kinds, {"20": ("edited", "edited"), "21": ("edited", "edited"),
                                 "22": ("superseded", "superseded/closed"), "23": ("closed", "superseded/closed"),
                                 "24": ("", "")})
        self.assertEqual((s["edited_accept"], s["edited_no"], s["superseded_closed_accept"], s["superseded_closed_no"]),
                         (1, 1, 1, 1))
        self.assertNotIn("stale_accept", s)  # never lumped
        text = "\n".join(out)
        self.assertIn("Edited only: 1 accepts, 1 NOs", text)
        self.assertIn("Superseded/closed/archived/forgotten: 1 accepts, 1 NOs", text)

    def test_parse_show_reads_the_written_date(self):
        self.assertEqual(vs.parse_show(SHOW["8"])[2], "2026-11-02")
        chat = "[#90 | ChatMessage | i:0.3 c:1 | session ab] John, 2026-11-05 10:00Z:\nhi"
        self.assertEqual(vs.parse_show(chat)[2], "2026-11-05")
        self.assertEqual(vs.parse_show("[#9 | Personal | i:0.5 c:1 | superseded by #40 | closed 2026-12-01 | 2026-10-01]\nx")[3],
                         ["superseded", "closed"])


if __name__ == "__main__":
    unittest.main()
