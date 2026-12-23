"""The voice-note transcript is public: it shows under the message it belongs to.

The voice-attachment-stt plugin writes the transcript into the user message's
private ``api_content`` sidecar (the model reads it).  The public projection
strips ``api_content`` -- so before this the browser only ever saw the audio
player, never the words.  These cases pin the public field that carries them,
and that the sidecar itself still stays private.
"""

from api.helpers import (
    _public_message_projection,
    _voice_transcripts_from_api_content,
)

_BLOCK = (
    "[Voice message transcript]\n"
    "The user spoke this audio clip, attached to the message above "
    "(voice-input-1798019096731.webm). Treat it as the user's own words; "
    "answer the message, not the file.\n"
    "\n"
    "Ciao Alfred, che Switch mi consigli?\n"
)


def test_parser_reads_file_and_text_from_one_block():
    found = _voice_transcripts_from_api_content("[Workspace::v1: /x]\n" + _BLOCK)
    assert found == [
        {"file": "voice-input-1798019096731.webm", "text": "Ciao Alfred, che Switch mi consigli?"}
    ]


def test_parser_is_empty_without_a_transcript_block():
    assert _voice_transcripts_from_api_content("plain user text") == []
    assert _voice_transcripts_from_api_content("") == []
    assert _voice_transcripts_from_api_content(None) == []


def test_parser_splits_two_clips_on_the_same_turn():
    second = _BLOCK.replace("voice-input-1798019096731.webm", "voice-input-1798019096732.webm")
    second = second.replace("Ciao Alfred, che Switch mi consigli?", "Secondo vocale.")
    found = _voice_transcripts_from_api_content(_BLOCK + "\n" + second)
    assert [row["file"] for row in found] == [
        "voice-input-1798019096731.webm",
        "voice-input-1798019096732.webm",
    ]
    assert found[1]["text"] == "Secondo vocale."


def test_public_projection_exposes_transcript_and_still_strips_api_content():
    message = {
        "role": "user",
        "content": "I've uploaded 1 file(s): /home/u/voice-input-1798019096731.webm",
        "attachments": ["voice-input-1798019096731.webm"],
        "api_content": "[Workspace::v1: /x]\n" + _BLOCK,
    }
    item = _public_message_projection(message, _enabled=False)
    assert item["voice_transcripts"] == [
        {"file": "voice-input-1798019096731.webm", "text": "Ciao Alfred, che Switch mi consigli?"}
    ]
    assert "api_content" not in item
    # The stored message is not mutated by the projection.
    assert message["api_content"].startswith("[Workspace::v1: /x]")


def test_public_projection_grants_no_transcript_to_assistant_rows():
    message = {
        "role": "assistant",
        "content": "Ecco il consiglio.",
        "api_content": _BLOCK,
    }
    item = _public_message_projection(message, _enabled=False)
    assert "voice_transcripts" not in item
