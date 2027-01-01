"""Local patch guard: the `phonon` engine on `/api/tts`.

The WebUI bubble speaks through `phonon` — the same Hermes command provider the
gateway uses (tts.providers.phonon.command). These tests drive the real
`_handle_tts` with a stub command script and assert the audio bytes come back,
the placeholders were substituted, and the persisted-engine allowlist accepts
`phonon` (a saved tts_engine=phonon request without an explicit engine).
"""
import io
import json
import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent

FAKE_AUDIO = b"ID3-fake-mp3-bytes"


def _fake_provider(tmp_path):
    script = tmp_path / "fake_phonon.sh"
    script.write_text(
        "#!/bin/bash\n"
        "set -eu\n"
        "printf '%s' \"$1\" > \"$(dirname \"$2\")/seen.txt\"\n"
        "printf '%s' \"$3\" > \"$(dirname \"$2\")/voice.txt\"\n"
        "printf '%s' 'ID3-fake-mp3-bytes' > \"$2\"\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return f"{script} {{input_path}} {{output_path}} {{voice}}"


def _drive(monkeypatch, tmp_path, payload, settings=None):
    from api import auth, routes
    from api import config as api_config

    monkeypatch.setattr(auth, "is_auth_enabled", lambda: False)
    tts_cfg = {
        "tts": {
            "providers": {
                "phonon": {"type": "command", "command": _fake_provider(tmp_path), "timeout": 30},
            }
        }
    }
    monkeypatch.setattr(api_config, "get_config", lambda: tts_cfg)
    monkeypatch.setattr(routes, "load_settings", lambda: dict(settings or {}))
    # fresh per-client limiter: every call here comes from the same test client
    monkeypatch.delattr(routes._handle_tts, "_tts_limiter", raising=False)
    raw = json.dumps(payload).encode()
    status = []
    handler = SimpleNamespace(
        command="POST",
        rfile=io.BytesIO(raw),
        wfile=io.BytesIO(),
        headers={"Content-Length": str(len(raw))},
        client_address=("127.0.0.1", 1234),
        send_response=status.append,
        send_header=lambda *a: None,
        end_headers=lambda: None,
    )
    routes._handle_tts(handler, None)
    return status, handler.wfile.getvalue()


def test_phonon_engine_runs_the_command_provider(monkeypatch, tmp_path):
    status, body = _drive(monkeypatch, tmp_path, {"text": "Ciao Alfred", "engine": "phonon"})
    assert status == [200]
    assert body == FAKE_AUDIO


def test_phonon_engine_persisted_setting_without_explicit_engine(monkeypatch, tmp_path):
    status, body = _drive(
        monkeypatch,
        tmp_path,
        {"text": "Ciao Alfred"},
        settings={"tts_engine": "phonon"},
    )
    assert status == [200]
    assert body == FAKE_AUDIO


def test_phonon_engine_rejects_a_bad_voice_token(monkeypatch, tmp_path):
    status, body = _drive(
        monkeypatch,
        tmp_path,
        {"text": "Ciao", "engine": "phonon", "voice": "x; rm -rf /"},
    )
    assert status == [400]
    assert body != FAKE_AUDIO


def test_phonon_engine_reports_missing_configuration(monkeypatch, tmp_path):
    from api import auth, routes
    from api import config as api_config

    monkeypatch.setattr(auth, "is_auth_enabled", lambda: False)
    monkeypatch.setattr(api_config, "get_config", lambda: {"tts": {"providers": {}}})
    monkeypatch.setattr(routes, "load_settings", lambda: {})
    monkeypatch.delattr(routes._handle_tts, "_tts_limiter", raising=False)
    raw = json.dumps({"text": "Ciao", "engine": "phonon"}).encode()
    status = []
    handler = SimpleNamespace(
        command="POST",
        rfile=io.BytesIO(raw),
        wfile=io.BytesIO(),
        headers={"Content-Length": str(len(raw))},
        client_address=("127.0.0.1", 1234),
        send_response=status.append,
        send_header=lambda *a: None,
        end_headers=lambda: None,
    )
    routes._handle_tts(handler, None)
    assert status == [503]


def test_static_wires_the_phonon_engine():
    ui = (ROOT / "static" / "ui.js").read_text(encoding="utf-8")
    assert "engine==='edge'||engine==='phonon'" in ui
    assert "_playEdgeTtsChunked(clean, btn, engine)" in ui
    assert "e==='edge'||e==='phonon'" in ui
    assert "engine:'phonon', profile:_chunkProfile" in ui
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert '<option value="phonon">' in html
