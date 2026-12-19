"""Local patch guard: voice-notes mode toggle + Telegram-style voice bubbles with speed.

Structural assertions only (this repo's idiom): the markup the boot code depends on, the
CSS that swaps the composer interface, the ui.js hooks that add the reply bubble and the
speed control, the boot recorder's attach-on-stop contract (never an implicit send), and
i18n parity for the keys the feature uses.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

I18N_KEYS = (
    "voice_notes_mode",
    "voice_notes_mode_short",
    "voice_notes_tap",
    "voice_notes_recording",
    "voice_notes_sending",
    "voice_notes_play",
    "voice_speed_aria",
    # reused by the recorder bar: stop-button label and the "attached, press Send" toast
    "voice_recording_active",
    "voice_raw_attached",
)


def _src(name: str) -> str:
    return (ROOT / "static" / name).read_text(encoding="utf-8")


def test_markup_has_compact_toggle_and_voice_bar():
    html = _src("index.html")
    assert 'id="btnVoiceToggle"' in html and 'role="switch"' in html
    # The toggle sits in the footer's right group (always visible, never inside
    # the horizontally scrolling .composer-left strip) and is a plain composer
    # icon button — no pill, no track, no text label.
    right = html.index('<div class="composer-right">')
    toggle = html.index('id="btnVoiceToggle"')
    send = html.index('id="btnSend"')
    assert right < toggle < send
    toggle_tag = html[html.rindex("<button", 0, toggle):html.index(">", toggle)]
    assert "icon-btn" in toggle_tag and "voice-notes-toggle" in toggle_tag
    assert 'class="voice-toggle-track"' not in html
    assert 'class="voice-toggle-label"' not in html
    assert 'id="voiceNotesBar"' in html and 'id="btnVoiceRecord"' in html
    # The bar is a flex item of the footer row (no extra vertical row above it).
    assert html.index('<div class="composer-footer">') < html.index('id="voiceNotesBar"') < html.index('<div class="composer-left">')
    # Recording state has its own glyphs: mic idle, stop square while recording.
    assert 'id="voiceRecordLabel"' in html and 'id="voiceRecordTimer"' in html
    assert 'class="vr-icon-mic"' in html and 'class="vr-icon-stop"' in html
    assert 'class="voice-record-dot"' in html


def test_css_swaps_the_composer_interface_and_styles_bubbles():
    css = _src("style.css")
    for needle in (
        "body.voice-notes-mode #voiceNotesBar{display:flex;}",
        ".voice-record-btn{",
        '.voice-notes-toggle[aria-checked="true"]{color:var(--accent);',
        ".voice-record-btn.recording .vr-icon-stop{display:block;}",
        ".voice-notes-bar.recording .voice-record-dot{display:inline-block;}",
        "body.voice-notes-recording .composer-box{",
        ".attach-voice-speed{",
        ".msg-voice-tts{",
        "body:not(.voice-notes-mode) .msg-voice-tts{display:none;}",
    ):
        assert needle in css, needle
    # The old labelled pill is gone.
    assert ".voice-toggle-switch" not in css
    # Text input and the send button stay usable in voice mode.
    assert "body.voice-notes-mode #msg{display:none" not in css
    assert "body.voice-notes-mode .composer-right{display:none" not in css
    # Phone layout: the record button keeps a 44 px touch target.
    assert "@media (max-width:640px){\n  .voice-record-btn{width:44px;height:44px;" in css


def test_ui_speed_constants_and_cycle_wired_into_voice_chip():
    ui = _src("ui.js")
    assert "const VOICE_PLAYBACK_RATES=[1,1.5,2];" in ui
    assert "function _cycleVoicePlaybackRate(){" in ui
    idx = ui.index("function _wireVoiceChip(chip){")
    body = ui[idx:idx + 2500]
    assert "querySelector('.attach-voice-speed')" in body
    assert "_cycleVoicePlaybackRate()" in body
    media_idx = ui.index("function _mediaPlayerHtml(")
    assert "attach-voice-speed" in ui[media_idx:media_idx + 2500]


def test_ui_reply_bubble_helpers_and_hooks():
    ui = _src("ui.js")
    for needle in (
        "function _ttsBubbleHash(",
        "function _applyTtsAudio(",
        "function _synthTtsBubble(",
        "function _wireTtsBubble(",
        "function _ensureTtsBubble(",
        "function _ensureTtsBubbles(",
        "function _initTtsBubbleObserver(",
        "window._voiceNotesBubblesRefresh=function",
        "window._voiceNotesReplyPlay=function",
        "_ttsBubbleCap(",
        "data-tts-url",
    ):
        assert needle in ui, needle
    auto_idx = ui.index("function autoReadLastAssistant(){")
    assert "voice-notes-mode" in ui[auto_idx:auto_idx + 500]
    assert "_voiceNotesReplyPlay" in ui[auto_idx:auto_idx + 500]
    assert "setTimeout(_initTtsBubbleObserver,0);" in ui


def test_boot_attaches_on_stop_and_never_sends_implicitly():
    boot = _src("boot.js")
    assert "hermes-voice-notes-mode" in boot
    assert "function _applyVoiceNotesMode(on, persist){" in boot
    assert "window._applyVoiceNotesMode=_applyVoiceNotesMode;" in boot
    # The old send-on-stop helper is gone: a finished recording is an attachment,
    # not a queued message. The user listens (or removes), then presses Send.
    assert "_vnSendBlob" not in boot
    attach_idx = boot.index("async function _vnAttachBlob(")
    attach_body = boot[attach_idx:boot.index("async function _vnStart(", attach_idx)]
    assert "S.pendingFiles.push(file)" in attach_body
    assert "renderTray()" in attach_body
    assert "voice_raw_attached" in attach_body
    assert "send(" not in attach_body
    idx = boot.index("rec.onstop=()=>{")
    body = boot[idx:idx + 1600]
    assert "_vnAttachBlob(blob, recMime)" in body
    # Recording state is set on start and cleaned up afterwards.
    assert "document.body.classList.add('voice-notes-recording')" in boot
    assert "bar.classList.add('recording')" in boot
    assert "document.body.classList.remove('voice-notes-recording')" in boot
    assert "voice_recording_active" in boot


def test_i18n_keys_parity_in_every_locale():
    i18n = _src("i18n.js")
    for key in I18N_KEYS:
        assert i18n.count(f"{key}:") >= 15, key
