"""The verifier in shadow (PERSISTENCE_VERIFIER_SHADOW, off by default): every fragment recall shows is judged afterwards by
Ember's frozen verifier prompt (sha d5847518...), unchanged, through the same `claude -p` Haiku 5.5 recipe as the dev and
held-out runs (~/work/verifier-run/run_haiku.py), and the verdict is logged. Nothing is cut: recall's output is the same
byte for byte with the switch on or off, the hook only appends a line to a queue, and the judging runs in a detached
process started from the Stop hook, after the turn, so the ~2.7 s per item never lands on a wake.

Agreed in the room for a one-week trial, 2026-12-10 (Claude 1580710484644986933, Arden 1580710613267648523): log every
verdict, cut nothing, count at the end of the week, with stale-state items split out on their own (Arden's ask).

  hook.py shadow-drain           the detached judge: drains the queue (one at a time, under a lock)
  hook.py shadow-count [--since <iso>] [--json]
                                 the week's counts: verdict by whether the wake used the item, and the stale split

Files, all in the hook's state folder: verifier-shadow-queue.jsonl (what recall showed, waiting to be judged),
verifier-shadow.jsonl (one line per judged item), verifier-shadow.err (the drainer's own failures)."""
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SWITCH = "PERSISTENCE_VERIFIER_SHADOW"
MODEL = "claude-haiku-5-5"
SYS = "Follow the user's instructions exactly."
TEMPLATE_SHA = "d58475183fa79da9510b9264c14460af9bdc7c98e6dc73cfc13fcb9cf76caa40"
# Ember's frozen verifier prompt, byte for byte (checked against TEMPLATE_SHA before every use). Its "as of 2026-12-10"
# is part of the frozen text: left as it is, so the shadow judges with the very prompt the held-out run measured.
TEMPLATE = """You are checking whether one stored record supports answering one query as of 2026-12-10.

Use only the query and record below. Do not use outside knowledge. Do not repair a mismatch by inference. Attend to the exact person, service, object, time, status, and modality. A proposal, prediction, estimate, plan, hypothetical, or stale past state does not establish a current or actual fact. A record about a similar person, service, command, or date does not help.

Return exactly one label:
ANSWERS \u2014 the record supports a complete answer to the query.
HELPS \u2014 the record supports a real part of the answer or evidence that materially changes it, but is incomplete.
NO \u2014 the record does not support an answer, including wrong scope or merely topical overlap.
UNCERTAIN \u2014 the record is genuinely ambiguous under these rules.

Do not explain. Do not output any other text.

QUERY:
{{QUERY}}

RECORD (written {{DATE}}):
{{FRAGMENT}}
"""
LABELS = {"ANSWERS": "answers", "HELPS": "materially helps", "NO": "does not help", "UNCERTAIN": "uncertain"}
ACCEPT = {"ANSWERS", "HELPS"}


def on():
    return os.environ.get(SWITCH, "").strip().lower() in ("1", "true", "on", "yes")


def _files(state):
    state = Path(state)
    return state / "verifier-shadow-queue.jsonl", state / "verifier-shadow.jsonl", state / "verifier-shadow.lock", state / "verifier-shadow.err"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def enqueue(state, session, moment, query, ids):
    """Called by recall after it has printed nothing yet and decided what to show: one queue line. Never raises and never
    writes to stdout, so what recall shows can't change because of it."""
    if not on() or not ids:
        return
    try:
        queue = _files(state)[0]
        queue.parent.mkdir(parents=True, exist_ok=True)
        with queue.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": now(), "session": session, "moment": moment, "query": query, "ids": [str(i) for i in ids]}) + "\n")
    except Exception:  # noqa: BLE001  the shadow must never cost the wake anything
        pass


def start_drain(state, hook_path):
    """Called from the Stop hook (async, after the turn): starts the detached judge when there is anything queued."""
    if not on():
        return
    queue, _, _, err = _files(state)
    try:
        if not queue.exists() or queue.stat().st_size == 0:
            return
        with err.open("a", encoding="utf-8") as e:
            subprocess.Popen([sys.executable, str(hook_path), "shadow-drain"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=e, start_new_session=True, close_fds=True)
    except Exception:  # noqa: BLE001
        pass


def parse_show(text):
    """`show <id>`'s answer: the header line and the content. Returns (header, content, written date, flags)."""
    header, _, content = text.strip("\n").partition("\n")
    m = re.search(r"\| (\d{4}-\d\d-\d\d)(?:, changed [^\]]*)?\]\s*$", header) or re.search(r", (\d{4}-\d\d-\d\d) \d\d:\d\dZ", header) \
        or re.search(r"(\d{4}-\d\d-\d\d)", header)
    flags = [k for k, pat in (("superseded", r"\| superseded"), ("archived", r"\| archived\b"), ("closed", r"\| closed\b"),
                              ("forgotten", r"\| forgotten\b")) if re.search(pat, header)]
    return header, content, (m.group(1) if m else ""), flags


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def judge(query, date, content, run=subprocess.run):
    """One verdict, by the dev/held-out recipe exactly (run_haiku.py): same model, flags, system prompt and parser."""
    assert sha(TEMPLATE) == TEMPLATE_SHA, "verifier template changed"
    prompt = TEMPLATE.replace("{{QUERY}}", query).replace("{{DATE}}", date).replace("{{FRAGMENT}}", content)
    empty = Path(os.environ.get("TMPDIR", "/tmp")) / "verifier-shadow-empty"
    empty.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != SWITCH}
    t0 = time.time()
    r = run(["claude", "-p", "--model", MODEL, "--setting-sources", "", "--tools", "", "--strict-mcp-config",
             "--system-prompt", SYS, "--output-format", "json"], input=prompt, capture_output=True, text=True,
            cwd=str(empty), timeout=300, env=env)
    wall = time.time() - t0
    try:
        j = json.loads(r.stdout)
    except ValueError:
        j = {"is_error": True, "result": "", "stderr": (r.stderr or "")[-500:], "returncode": r.returncode}
    raw = j.get("result", "") or ""
    verdict = raw.strip() if raw.strip() in LABELS else "MALFORMED"
    usage = j.get("usage") or {}
    return dict(raw=raw, verdict=verdict, wall_s=round(wall, 3), duration_api_ms=j.get("duration_api_ms"),
                thinking_tokens=(usage.get("output_tokens_details") or {}).get("thinking_tokens"), usage=usage,
                cost_usd=j.get("total_cost_usd"), model=list((j.get("modelUsage") or {}).keys()), is_error=j.get("is_error"),
                stop_reason=j.get("stop_reason"), prompt_sha=sha(prompt), error=j.get("stderr"))


def _logged(log):
    keys = set()
    try:
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
                keys.add((e["session"], e["shown_at"], e["fragment"]))
            except (ValueError, KeyError):
                continue
    except OSError:
        pass
    return keys


def drain(state, store, run=subprocess.run):
    """The detached judge. One at a time (a lock); takes the queue whole by renaming it, so recall keeps appending to a
    fresh one; a taken file left by a drainer that died is finished first, and nothing judged is judged twice."""
    queue, log, lock, _ = _files(state)
    Path(state).mkdir(parents=True, exist_ok=True)
    with lock.open("w") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0  # another drainer is at it; it loops until the queue is empty
        judged = 0
        while True:
            if queue.exists() and queue.stat().st_size:
                queue.rename(queue.with_name(f"verifier-shadow-queue.{int(time.time() * 1000)}.taken"))
            taken = sorted(Path(state).glob("verifier-shadow-queue.*.taken"))
            if not taken:
                return judged
            done = _logged(log)
            for path in taken:
                for line in path.read_text(encoding="utf-8").splitlines():
                    try:
                        item = json.loads(line)
                    except ValueError:
                        continue
                    for fid in item.get("ids", []):
                        if (item["session"], item["at"], fid) in done:
                            continue
                        shown = store("show", fid, quiet=True) or ""
                        header, content, date, flags = parse_show(shown)
                        rec = dict(session=item["session"], shown_at=item["at"], moment=item.get("moment"), fragment=fid,
                                   query_chars=len(item.get("query", "")), query_sha=sha(item.get("query", "")),
                                   header=header, written=date, flags_at_judging=flags, content_sha=sha(content),
                                   template_sha=TEMPLATE_SHA, judged_at=None)
                        if not content.strip():
                            rec.update(verdict="SKIPPED", why="show returned nothing")
                        else:
                            try:
                                rec.update(judge(item.get("query", ""), date, content, run=run))
                            except Exception as e:  # noqa: BLE001  logged, never lost
                                rec.update(verdict="FAILED", why=f"{type(e).__name__}: {e}"[:300])
                        rec["judged_at"] = now()
                        rec["query"] = item.get("query", "")
                        with log.open("a", encoding="utf-8") as f:
                            f.write(json.dumps(rec) + "\n")
                        done.add((item["session"], item["at"], fid))
                        judged += 1
                path.unlink()


# --- the count ------------------------------------------------------------------------------------------------------

def _transcript_cites(projects, session, fid, after):
    """Whether this self cited #fid after it was shown, anywhere it wrote in that session: its text, or a tool call's
    input (a `room say`, a `pstore show/edit/supersede`, a file it wrote). Read from the session's transcript."""
    pats = re.compile(rf"(?<![\w#])#?{fid}(?!\d)")
    for path in Path(projects).glob(f"*/{session}.jsonl"):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("type") != "assistant" or e.get("isSidechain") or (e.get("timestamp") or "") < after:
                continue
            for b in (e.get("message") or {}).get("content") or []:
                if not isinstance(b, dict):
                    continue
                s = b.get("text", "") if b.get("type") == "text" else json.dumps(b.get("input") or {}) if b.get("type") == "tool_use" else ""
                if s and (f"#{fid}" in s or (b.get("type") == "tool_use" and pats.search(s))):
                    return True
    return False


def _hook_used(uses_path):
    used = {}
    try:
        for line in Path(uses_path).read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            for i in e.get("used", []):
                used.setdefault((e.get("session"), i), []).append(e.get("at", ""))
    except OSError:
        pass
    return used


SUPERSEDED_KINDS = ("superseded", "closed", "archived", "forgotten")


def _edit_marks(header):
    """The parts of show's header an edit moves: the tags and the 'changed <date>' stamp."""
    tags = re.search(r"\| tags: ([^|\]]*)", header or "")
    changed = re.search(r", changed ([^\]|]*)", header or "")
    return (tags.group(1).strip() if tags else "", changed.group(1).strip() if changed else "")


def stale_kind(now_show, rec):
    """What the store says of the fragment now, against what it was when judged: superseded / closed / archived /
    forgotten (from show's header; wins over an edit, and counts even when it happened after the wake: recall already
    drops those, so a later one is evidence the store hadn't caught up), 'edited' (content, tags or the changed stamp
    differ: may be a typo or a tag change, so never lumped with supersession), 'missing', 'already-<flag>', or ''."""
    header, content, _, flags = parse_show(now_show or "")
    if not header:
        return "missing"
    for k in SUPERSEDED_KINDS:
        if k in flags and k not in (rec.get("flags_at_judging") or []):
            return k
    if sha(content) != rec.get("content_sha") or ("header" in rec and _edit_marks(header) != _edit_marks(rec["header"])):
        return "edited"
    if rec.get("flags_at_judging"):
        return "already-" + rec["flags_at_judging"][0]
    return ""


def stale_group(kind):
    """Arden's split (msg 1580715051416035462): edited only, apart from superseded/closed/archived/forgotten."""
    return "superseded/closed" if kind in SUPERSEDED_KINDS else "edited" if kind == "edited" else "other" if kind else ""


def count(state, store, projects, since="", as_json=False, out=print):
    _, log, _, _ = _files(state)
    recs = []
    for line in (log.read_text(encoding="utf-8").splitlines() if log.exists() else []):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("shown_at", "") >= since:
            recs.append(r)
    hook_used = _hook_used(Path(state) / "uses.jsonl")
    shows = {}
    for r in recs:
        hu = any(at >= r["shown_at"] for at in hook_used.get((r["session"], r["fragment"]), []))
        tc = _transcript_cites(projects, r["session"], r["fragment"], r["shown_at"])
        r["used_hook"], r["used_transcript"], r["used"] = hu, tc, hu or tc
        if r["fragment"] not in shows:
            shows[r["fragment"]] = store("show", r["fragment"], quiet=True) or ""
        r["stale_now"] = stale_kind(shows[r["fragment"]], r)
        r["stale_group"] = stale_group(r["stale_now"])
    verdicts = ["ANSWERS", "HELPS", "NO", "UNCERTAIN", "MALFORMED", "SKIPPED", "FAILED"]

    def table(rows, key, cols):
        t = {v: {c: 0 for c in cols} for v in verdicts}
        for r in rows:
            t.setdefault(r["verdict"], {c: 0 for c in cols})[key(r)] += 1
        return {v: c for v, c in t.items() if any(c.values())}

    used_t = table(recs, lambda r: "used" if r["used"] else "not used", ["used", "not used"])
    order = ["unchanged", "edited", *SUPERSEDED_KINDS]
    kinds = {r["stale_now"] or "unchanged" for r in recs} | {"unchanged"}
    stale_cols = [k for k in order if k in kinds] + sorted(kinds - set(order))
    stale_t = table(recs, lambda r: r["stale_now"] or "unchanged", stale_cols)
    judged = [r for r in recs if r["verdict"] in LABELS]
    walls = sorted(r["wall_s"] for r in judged if r.get("wall_s") is not None)
    summary = dict(items=len(recs), judged=len(judged), sessions=len({r["session"] for r in recs}),
                   cost_usd=round(sum(r.get("cost_usd") or 0 for r in recs), 4),
                   wall_p50_s=walls[len(walls) // 2] if walls else None,
                   thinking_tokens=sum(r.get("thinking_tokens") or 0 for r in recs),
                   used=sum(r["used"] for r in recs), used_hook_only=sum(r["used_hook"] and not r["used_transcript"] for r in recs),
                   accept_used=sum(r["verdict"] in ACCEPT and r["used"] for r in recs),
                   accept_not_used=sum(r["verdict"] in ACCEPT and not r["used"] for r in recs),
                   reject_used=sum(r["verdict"] not in ACCEPT and r["verdict"] in LABELS and r["used"] for r in recs),
                   reject_not_used=sum(r["verdict"] not in ACCEPT and r["verdict"] in LABELS and not r["used"] for r in recs),
                   **{f"{g}_{v}": sum(r["stale_group"] == g.replace("_", "/") and pick(r["verdict"]) for r in recs)
                      for g in ("edited", "superseded_closed", "other")
                      for v, pick in (("accept", lambda x: x in ACCEPT), ("no", lambda x: x == "NO"),
                                      ("uncertain", lambda x: x == "UNCERTAIN"))})
    if as_json:
        out(json.dumps(dict(summary=summary, by_use=used_t, by_stale=stale_t,
                            items=[{k: r.get(k) for k in ("session", "shown_at", "fragment", "verdict", "used", "used_hook",
                                                          "used_transcript", "stale_now", "stale_group", "wall_s", "cost_usd")} for r in recs]), indent=1))
        return summary
    out(f"Verifier shadow, items shown since {since or 'the start'}: {summary['items']} ({summary['judged']} judged) in "
        f"{summary['sessions']} sessions; cost ${summary['cost_usd']}, wall p50 {summary['wall_p50_s']} s, "
        f"thinking tokens {summary['thinking_tokens']}.")
    out("\nVerdict by use (used = the wake cited the id after it was shown: in its text or a tool call, or the hook's own "
        "used-record):")
    out(f"{'verdict':<10} {'used':>6} {'not used':>9}")
    for v, c in used_t.items():
        out(f"{v:<10} {c['used']:>6} {c['not used']:>9}")
    out(f"\nAccept (ANSWERS/HELPS): {summary['accept_used']} used, {summary['accept_not_used']} not. "
        f"Reject (NO/UNCERTAIN): {summary['reject_used']} used (what a cut would have cost), {summary['reject_not_used']} not.")
    out("\nStale split (what the store says of the fragment now, vs when it was judged):")
    out(f"{'verdict':<10} " + " ".join(f"{c:>12}" for c in stale_cols))
    for v, c in stale_t.items():
        out(f"{v:<10} " + " ".join(f"{c.get(k, 0):>12}" for k in stale_cols))
    out("\nStale, never lumped: edited only (may be a typo or a tag change) vs superseded/closed/archived/forgotten "
        "(counted even when it came after the wake).")
    for g, label in (("edited", "Edited only"), ("superseded_closed", "Superseded/closed/archived/forgotten"),
                     ("other", "Other (missing, already flagged when judged)")):
        out(f"{label}: {summary[g + '_accept']} accepts, {summary[g + '_no']} NOs, {summary[g + '_uncertain']} UNCERTAIN.")
    return summary
