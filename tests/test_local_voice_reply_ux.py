"""Local patch guard: voice-notes replies — audio bubble above a small transcript,
and the voice-turn note for concise spoken answers.

Structural assertions in this repo's idiom:
- the bubble is inserted BEFORE `.msg-body` so the audio sits above the transcript;
- the stylesheet shrinks the assistant body inside voice-notes mode;
- a send carrying an audio attachment in voice-notes mode posts `voice_turn: true`;
- the API threads `voice_turn` from /api/chat/start down to the worker kwargs;
- the streaming worker arms `agent._spoken_reply_pending` for a voice turn.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _src(name: str) -> str:
    return (ROOT / "static" / name).read_text(encoding="utf-8")


def _api(name: str) -> str:
    return (ROOT / "api" / name).read_text(encoding="utf-8")


def test_bubble_is_inserted_before_the_message_body():
    ui = _src("ui.js")
    idx = ui.index("function _ensureTtsBubble(container){")
    body = ui[idx:ui.index("function _ensureTtsBubbles(root){", idx)]
    assert "kidsNow.find(c=>c.classList&&c.classList.contains('msg-body'))" in body
    assert "container.insertBefore(node, bodyEl||foot);" in body


def test_css_makes_the_transcript_small_in_voice_notes_mode():
    css = _src("style.css")
    assert 'body.voice-notes-mode .msg-row[data-role="assistant"] .msg-body,' in css
    assert 'body.voice-notes-mode .assistant-segment .msg-body{font-size:12px;line-height:1.5;color:var(--muted);}' in css


def test_send_flags_a_voice_turn_only_in_voice_notes_mode():
    js = _src("messages.js")
    assert "document.body.classList.contains('voice-notes-mode')" in js
    assert "startsWith('audio/')" in js
    assert "voice_turn:_voiceTurn||undefined," in js
    # the flag is declared before the /api/chat/start payload uses it
    assert js.index("let _voiceTurn=false;") < js.index("voice_turn:_voiceTurn||undefined,")


def test_api_threads_voice_turn_from_chat_start_to_the_worker():
    routes = _api("routes.py")
    assert '"voice_turn": body.get("voice_turn") is True,' in routes
    assert "def _local_agent_worker_kwargs(*, model_provider, goal_related: bool, moa_config, voice_turn: bool = False)" in routes
    assert 'kwargs["voice_turn"] = True' in routes
    # both the adapter delegate and the direct start carry the flag
    assert routes.count("voice_turn=voice_turn,") >= 3


def test_streaming_arms_the_spoken_reply_marker_for_a_voice_turn():
    streaming = _api("streaming.py")
    assert "voice_turn=False," in streaming
    assert "agent._spoken_reply_pending = True" in streaming
    assert "agent._spoken_reply_pending = False" in streaming
    # the marker is armed right before the conversation runs
    assert streaming.index("agent._spoken_reply_pending = True") < streaming.index("result = agent.run_conversation(**_run_conversation_kwargs)")
