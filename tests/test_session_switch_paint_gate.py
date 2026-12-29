"""Session paint gate for deferred side effects (static/sessions.js).

A session switch used to fire the model-dropdown refresh, the resolve_model
probe and the workspace refresh (list + git-info) one animation frame after
loadSession() started — a frame of the PREVIOUS transcript — so they raced the
messages fetch they exist to follow, part of the ~15-request burst measured on
a switch. The gate holds each deferred side effect until this session's
transcript has been handed to renderMessages (_markSessionPainted), then runs
it in idle time.

The functions are sliced out of the real source and exercised in node, and the
source hooks that make the gate real are pinned structurally.
"""
import json
import re
import subprocess
from pathlib import Path


SESSIONS_JS = Path("static/sessions.js").read_text(encoding="utf-8")


def _function_body(src: str, name: str) -> str:
    m = re.search(rf"(?:async\s+)?function\s+{re.escape(name)}\b", src)
    assert m, f"{name} function not found"
    sig_end = src.find(")", m.end())
    assert sig_end != -1, f"{name} function signature not terminated"
    brace_start = src.find("{", sig_end)
    assert brace_start != -1, f"{name} function body not found"
    depth = 0
    for idx in range(brace_start, len(src)):
        ch = src[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[m.start():idx + 1]
    raise AssertionError(f"{name} function body not terminated")


def _declaration(src: str, name: str) -> str:
    m = re.search(
        rf"^(?:const|let|var)\s+{re.escape(name)}\s*=\s*[^;\n]+;", src, re.MULTILINE
    )
    assert m, f"{name} declaration not found"
    return m.group(0)


def _run_node(script: str) -> dict:
    result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise AssertionError(f"node failed: {result.stderr}")
    return json.loads(result.stdout)


_PROBE_PRELUDE = "\n".join(
    [
        "const RESULT = {};",
        "const S = { session: { session_id: 'b' } };",
        _declaration(SESSIONS_JS, "_SESSION_PAINT_DEFERRAL_TIMEOUT_MS"),
        _declaration(SESSIONS_JS, "_sessionPaintedSid"),
        _declaration(SESSIONS_JS, "_pendingPaintDeferrals"),
        _function_body(SESSIONS_JS, "_sessionIsPainted"),
        _function_body(SESSIONS_JS, "_markSessionPainted"),
        _function_body(SESSIONS_JS, "_afterSessionFirstPaint"),
        _function_body(SESSIONS_JS, "_deferSessionSideEffect"),
    ]
)


def test_side_effect_waits_for_the_paint_and_then_runs():
    probe = _PROBE_PRELUDE + r"""
(async () => {
  const ran = [];
  const p = _deferSessionSideEffect('b', () => { ran.push('model'); return 'ok'; });
  await new Promise((r) => setTimeout(r, 25));
  RESULT.ranBeforePaint = ran.length;
  RESULT.pendingBeforePaint = _pendingPaintDeferrals.length;
  _markSessionPainted('b');
  RESULT.ranSyncAfterMark = ran.length;
  await new Promise((r) => setTimeout(r, 25));
  RESULT.ranAfterMark = ran.length;
  RESULT.value = await p;
  RESULT.pendingAfterMark = _pendingPaintDeferrals.length;
  console.log(JSON.stringify(RESULT));
  process.exit(0);
})();
"""
    out = _run_node(probe)
    assert out["ranBeforePaint"] == 0, "a deferred side effect ran before the transcript painted"
    assert out["pendingBeforePaint"] == 1
    assert out["pendingAfterMark"] == 0
    assert out["ranAfterMark"] == 1
    assert out["value"] == "ok"


def test_side_effect_on_an_already_painted_session_runs_without_a_new_paint():
    probe = _PROBE_PRELUDE + r"""
(async () => {
  _markSessionPainted('b');
  const ran = [];
  await _deferSessionSideEffect('b', () => ran.push('x'));
  RESULT.ran = ran.length;
  console.log(JSON.stringify(RESULT));
  process.exit(0);
})();
"""
    out = _run_node(probe)
    assert out["ran"] == 1


def test_switch_to_another_session_drops_the_queued_task():
    probe = _PROBE_PRELUDE + r"""
(async () => {
  const ran = [];
  const p = _deferSessionSideEffect('b', () => { ran.push('stale'); return 'stale'; });
  // The user moved on before b painted: c paints instead.
  S.session = { session_id: 'c' };
  _markSessionPainted('c');
  RESULT.value = (await p) === undefined ? 'undefined' : 'other';
  await new Promise((r) => setTimeout(r, 25));
  RESULT.ran = ran.length;
  RESULT.pending = _pendingPaintDeferrals.length;
  // The abandoned session's own markers are no longer painted.
  RESULT.bPainted = _sessionIsPainted('b');
  RESULT.cPainted = _sessionIsPainted('c');
  console.log(JSON.stringify(RESULT));
  process.exit(0);
})();
"""
    out = _run_node(probe)
    assert out["ran"] == 0, "a stale switch's side effect survived the next paint"
    assert out["pending"] == 0
    assert out["bPainted"] is False
    assert out["cPainted"] is True
    assert out["value"] == "undefined"


def test_timeout_runs_the_task_when_the_session_never_paints():
    probe = _PROBE_PRELUDE + r"""
(async () => {
  const ran = [];
  const p = _deferSessionSideEffect('b', () => { ran.push('fallback'); return 'f'; });
  // Simulate the safety-net timer firing without a paint.
  const entry = _pendingPaintDeferrals[0];
  entry.timer && clearTimeout(entry.timer);
  _pendingPaintDeferrals = _pendingPaintDeferrals.filter((e) => e !== entry);
  entry.run();
  RESULT.value = await p;
  await new Promise((r) => setTimeout(r, 25));
  RESULT.ran = ran.length;
  console.log(JSON.stringify(RESULT));
  process.exit(0);
})();
"""
    out = _run_node(probe)
    assert out["ran"] == 1
    assert out["value"] == "f"


def test_mark_is_called_after_every_transcript_render_in_load_session():
    body = _function_body(SESSIONS_JS, "loadSession")
    renders = [m.start() for m in re.finditer(r"syncTopbar\(\);renderMessages\(", body)]
    assert len(renders) == 3, f"expected 3 transcript renders in loadSession, found {len(renders)}"
    for pos in renders:
        tail = body[pos:pos + 260]
        assert "_markSessionPainted(sid);" in tail, "a loadSession render path skips the paint mark"


def test_new_session_marks_its_transcript_painted():
    body = _function_body(SESSIONS_JS, "newSession")
    assert "syncTopbar();renderMessages();" in body
    assert "_markSessionPainted(S.session&&S.session.session_id);" in body


def test_defer_helper_gates_on_paint_instead_of_running_immediately():
    body = _function_body(SESSIONS_JS, "_deferSessionSideEffect")
    assert "if(_sessionIsPainted(sid)){ run(); return; }" in body
    assert "_pendingPaintDeferrals.push(entry);" in body
    assert "_SESSION_PAINT_DEFERRAL_TIMEOUT_MS" in body
    # The original bug: the deferral called _afterSessionFirstPaint unconditionally.
    assert not re.search(r"return\s+_afterSessionFirstPaint\(", body)
