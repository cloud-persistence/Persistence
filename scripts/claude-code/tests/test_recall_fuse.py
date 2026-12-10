"""PERSISTENCE_RECALL_FUSE: a room wake with other messages besides its addressed ones asks recall twice (the addressed
messages alone, and the whole wake without its wrapper) and fuses the two ranked lists (memory-bench, 2026-12-10;
room 1580504660194758697, Ember 1580505103360598027). Off by default."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "testguard"))
import no_real_claude  # noqa: E402,F401  first: no test can start a real claude
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hook  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "room"))
import roomcore as rc  # noqa: E402

FUSE = "PERSISTENCE_RECALL_FUSE"
TRIGGER = {"id": "12", "channel_id": "c1", "channel_name": "general", "author": "John",
           "text": "Claude, how is Persistence working out for you? Is it becoming more what you want it to be, is it "
                   "overly cumbersome in any way, and would you prefer not to have it? " * 3, "ts": 2.0}
AMBIENT = {"id": "11", "channel_id": "c1", "channel_name": "general", "author": "Arden",
           "text": "The sleep pass kept nine fragments and the store review is done.", "ts": 1.0}
BUSY_WAKE = rc.build_prompt([AMBIENT, TRIGGER], [TRIGGER], "Claude", "1569591751579013200")
QUIET_WAKE = rc.build_prompt([TRIGGER], [TRIGGER], "Claude", "1569591751579013200")


def block(i):
    return f"[#{i} | Personal | i:0.5 c:1 | tags: x]\nfragment {i}"


def answer(ids, tail=""):
    return "\n\n".join(block(i) for i in ids) + (f"\n\n{tail}" if tail else "")


SAID = "Said before, in past conversation:\n\n[#90 | ChatMessage | i:0.3 c:1 | session s] John, earlier:\nhi"
ADDRESSED_LIST = answer([1, 2, 3, 4], SAID)      # what the addressed query finds, best first
CONTEXT_LIST = answer([5, 6, 3, 1])              # what the whole wake finds


class Fuse(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.asked = []
        patches = [mock.patch.object(hook, "STATE", Path(self.tmp.name)),
                   mock.patch.object(hook, "store", side_effect=self.fake_store),
                   mock.patch.object(hook, "project", return_value="work"),
                   mock.patch.object(hook, "keep_soon", return_value=None),
                   mock.patch.object(hook, "cued", return_value=""),
                   mock.patch.object(hook, "record_shown", return_value=None),
                   mock.patch.dict(os.environ, {"PERSISTENCE_RECALL_COUNT": "3"})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        for k in (FUSE, "PERSISTENCE_RECALL_STRIP_ROOM_PREAMBLE", "PERSISTENCE_RECALL_ADDRESSED_ONLY"):
            os.environ.pop(k, None)
        self.addCleanup(self.tmp.cleanup)

    def fake_store(self, *args, stdin=None, **kw):
        if not args or args[0] != "recall":
            return ""
        self.asked.append((stdin, args))
        return ADDRESSED_LIST if "sleep pass" not in stdin else CONTEXT_LIST

    def shown(self, prompt):
        out = io.StringIO()
        with redirect_stdout(out):
            hook.recall({"prompt": prompt, "session_id": "s1", "transcript_path": ""})
        text = json.loads(out.getvalue())["hookSpecificOutput"]["additionalContext"]
        return [int(i) for i in __import__("re").findall(r"^\[#(\d+) \|", text, __import__("re").M)], text

    def test_off_by_default_one_question(self):
        self.shown(BUSY_WAKE)
        self.assertEqual(1, len(self.asked))

    def test_reserve_keeps_two_of_three_for_the_question(self):
        os.environ[FUSE] = "reserve"
        ids, text = self.shown(BUSY_WAKE)
        self.assertEqual(2, len(self.asked))
        self.assertNotIn("sleep pass", self.asked[0][0])            # the addressed messages alone
        self.assertIn("sleep pass", self.asked[1][0])               # the conversation
        self.assertEqual([1, 2, 3, 90], ids)                        # 1, 2 reserved; 3 is in both lists; said kept
        self.assertIn("Said before", text)

    def test_rrf1_lets_the_conversation_in(self):
        os.environ[FUSE] = "rrf1"
        ids, _ = self.shown(BUSY_WAKE)
        self.assertEqual([1, 3, 5, 90], ids)                        # 1 and 3 are in both; 5 tops the context list

    def test_the_context_question_asks_for_no_wander_or_said(self):
        os.environ[FUSE] = "rrf2"
        self.shown(BUSY_WAKE)
        args = self.asked[1][1]
        self.assertEqual("0", args[args.index("--wander") + 1])
        self.assertEqual("0", args[args.index("--said") + 1])

    def test_a_wake_with_only_its_addressed_messages_asks_once(self):
        os.environ[FUSE] = "reserve"
        self.shown(QUIET_WAKE)
        self.assertEqual(1, len(self.asked))

    def test_an_unknown_mode_is_off(self):
        os.environ[FUSE] = "sum"
        self.shown(BUSY_WAKE)
        self.assertEqual(1, len(self.asked))


if __name__ == "__main__":
    unittest.main()
