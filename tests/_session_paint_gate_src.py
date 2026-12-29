"""Source slice for the session paint gate in static/sessions.js.

Function-slicing harnesses extract loadSession()/newSession() out of
static/sessions.js and execute them in node/vm. Both now call
_markSessionPainted(), and the deferred side effects run through
_deferSessionSideEffect() which reads the gate state, so a harness that
executes those functions has to carry the real gate block too — same convention
as tests._switch_cache_src: resolve the closure in the harness, never guard the
call in product code (a typeof guard there would be a silent production kill
switch).
"""
from pathlib import Path

SESSIONS_JS = Path(__file__).resolve().parents[1] / "static" / "sessions.js"
_BLOCK_START = "function _afterSessionFirstPaint("
_BLOCK_END = "\nfunction _deferWorkspaceRefreshForSession("


def session_paint_gate_source() -> str:
    src = SESSIONS_JS.read_text(encoding="utf-8")
    start = src.index(_BLOCK_START)
    end = src.index(_BLOCK_END, start)
    return src[start:end] + "\n"
