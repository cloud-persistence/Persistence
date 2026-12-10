"""The core's SessionStart parts take turns (hook.in_turn): Claude Code places hook outputs in the order they finish,
seen 4,3,2,5,1 and 3,5,1,4,2 on 2026-12-10. Part n writes after part n-1 has, with a bounded wait that fails open."""
import io
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "testguard"))
import no_real_claude  # noqa: E402,F401
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hook  # noqa: E402


class Recorder(io.StringIO):
    def __init__(self, order, lock):
        super().__init__()
        self.order, self.lock = order, lock

    def write(self, text):
        with self.lock:
            self.order.append(text)
        return len(text)


class CorePartsInTurn(unittest.TestCase):
    EVENT = {"session_id": "s1", "source": "startup"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (mock.patch.object(hook, "STATE", Path(self.tmp.name)),
                  mock.patch.dict(os.environ, {"PERSISTENCE_CORE_PART_WAIT": "2"})):
            p.start()
            self.addCleanup(p.stop)
        self.order, self.lock = [], threading.Lock()
        out = Recorder(self.order, self.lock)
        p = mock.patch.object(hook.sys, "stdout", out)
        p.start()
        self.addCleanup(p.stop)

    def run_parts(self, delays, skip=()):
        started = time.time()

        def one(part):
            time.sleep(delays[part])
            hook.in_turn(self.EVENT, part, f"part{part}", started=started)

        threads = [threading.Thread(target=one, args=(n,)) for n in delays if n not in skip]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return time.time() - started

    def test_parts_finishing_out_of_order_write_in_order(self):
        # the order seen on 2026-12-10: 4,3,2,5,1 finishing
        self.run_parts({1: 0.4, 2: 0.15, 3: 0.1, 4: 0.0, 5: 0.3})
        self.assertEqual([f"part{n}" for n in range(1, 6)], self.order)

    def test_a_stuck_part_costs_the_rest_the_wait_never_their_text(self):
        took = self.run_parts({2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0}, skip=(1,))
        self.assertEqual([f"part{n}" for n in range(2, 6)], self.order)
        self.assertLess(took, 4)

    def test_parts_slow_to_be_ready_still_wait_their_turn(self):
        # 2026-12-10 08:13Z: each part took ~10 s to build the core, longer than the wait; counted from the process
        # start, the wait had run out before any part was ready. It counts from being ready.
        self.run_parts({1: 4.0, 2: 2.6, 3: 2.5, 4: 2.4, 5: 2.7})  # ready past the wait (2) from the start
        self.assertEqual([f"part{n}" for n in range(1, 6)], self.order)

    def test_a_mark_from_an_earlier_start_is_not_this_ones(self):
        # A resumed session starts again under the same id: last start's mark must not let part 2 go first.
        mark = hook.part_done(self.EVENT, 1)
        mark.write_text("old")
        os.utime(mark, (time.time() - 600, time.time() - 600))
        self.run_parts({1: 0.3, 2: 0.0})
        self.assertEqual(["part1", "part2"], self.order)

    def test_an_empty_part_still_marks_so_the_next_need_not_wait(self):
        started = time.time()
        hook.in_turn(self.EVENT, 1, "", started=started)
        t = time.time()
        hook.in_turn(self.EVENT, 2, "part2", started=started)
        self.assertLess(time.time() - t, 1)
        self.assertEqual(["part2"], self.order)

    def test_wait_zero_turns_it_off(self):
        os.environ["PERSISTENCE_CORE_PART_WAIT"] = "0"
        t = time.time()
        hook.in_turn(self.EVENT, 3, "part3", started=t)
        self.assertLess(time.time() - t, 0.5)


class TheNoteIsNeverCut(unittest.TestCase):
    """With WHOBEFORENOTEINCORE the note follows the people, where the parts' cut falls: fragments make way for it."""

    def frag(self, i, kind="Relational"):
        return f"[#{i} | {kind} | i:0.8 c:0.5 | 2026-12-10]\n" + ("x" * 2000) + "\n\n"

    def test_a_note_past_the_cut_is_kept_and_fragments_are_named_instead(self):
        note = "## Where I am (my working note)\n\nthe bench is running\n\n"
        whole = "".join(self.frag(i, "Identity") for i in range(1, 4)) + "".join(self.frag(i) for i in range(4, 25)) \
            + note + "".join(self.frag(i, "Personal") for i in range(25, 40))
        with mock.patch.dict(os.environ, {"PERSISTENCE_CORE_CHARS": str(5 * hook.CAP)}):
            pieces = hook.core_parts(whole)
        self.assertLessEqual(len(pieces), hook.PARTS - 1 + 1)
        kept = "".join(pieces[:-1])
        self.assertIn("the bench is running", kept)
        self.assertTrue(kept.startswith("[#1 |"), "identity still leads")
        left = pieces[-1]
        self.assertIn("did not fit", left)
        shown = set(re.findall(r"^\[#(\d+) \|", kept, re.M))
        named = set(re.findall(r"#(\d+)", left))
        self.assertEqual(set(str(i) for i in range(1, 40)), shown | named, "every fragment shown or named")
        self.assertFalse(shown & named)
        self.assertTrue(all(len(p) <= hook.CAP for p in pieces))

    def test_note_first_cores_are_cut_as_before(self):
        whole = "## Where I am (my working note)\n\nnote\n\n" + "".join(self.frag(i) for i in range(1, 40))
        with mock.patch.dict(os.environ, {"PERSISTENCE_CORE_CHARS": str(5 * hook.CAP)}):
            pieces = hook.core_parts(whole)
        self.assertTrue(pieces[0].startswith("## Where I am"))
        self.assertEqual(4, len(pieces))


if __name__ == "__main__":
    unittest.main()
