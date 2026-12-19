"""Local patch guard: voice-notes mode toggle + Telegram-style voice bubbles with speed.

Structural assertions only (this repo's idiom): the markup the boot code depends on, the
CSS that styles the recording state, the ui.js hooks that turn the primary button into the
recorder, the boot recorder's attach-on-stop contract (never an implicit send), and i18n
parity for the keys the feature uses.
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
    # reused by the recorder strip: stop-button label and the "attached, press Send" toast
    "voice_recording_active",
    "voice_raw_attached",
)


def _src(name: str) -> str:
    return (ROOT / "static" / name).read_text(encoding="utf-8")


def test_markup_has_toggle_after_model_and_recording_strip():
    html = _src("index.html")
    assert 'id="btnVoiceToggle"' in html and 'role="switch"' in html
    # The activation toggle lives in the left toolbar right after the model chip
    # (not in composer-right and not inside a separate voice bar).
    toggle = html.index('id="btnVoiceToggle"')
    model = html.index('id="composerModelChip"')
    after_model = html.index('</div>', html.index('</select>', model)) + len('</div>')
    assert model < toggle
    assert html.index('id="btnAttach"') < model
    right = html.index('<div class="composer-right">')
    assert toggle < right
    toggle_tag = html[html.rindex("<button", 0, toggle):html.index(">", toggle)]
    assert "icon-btn" in toggle_tag and "voice-notes-toggle" in toggle_tag
    assert 'class="voice-toggle-track"' not in html
    assert 'class="voice-toggle-label"' not in html
    # No separate record button / voice bar: the Send button stays the primary
    # control and ui.js makes it the microphone while in voice-notes mode.
    assert 'id="voiceNotesBar"' not in html and 'id="btnVoiceRecord"' not in html
    assert 'id="btnSend"' in html
    # Recording feedback is a compact strip above the textarea (like mic-status).
    assert 'id="voiceNotesRecStatus"' in html
    assert 'id="voiceRecordLabel"' in html and 'id="voiceRecordTimer"' in html
    assert 'data-i18n="voice_notes_recording"' in html


def test_css_styles_recording_state_and_bubbles():
    css = _src("style.css")
    for needle in (
        '.voice-notes-toggle[aria-checked="true"]{color:var(--accent);',
        ".send-btn.recording{",
        ".voice-notes-rec-status[hidden]{display:none;}",
        "body.voice-notes-recording .composer-box{",
        ".attach-voice-speed{",
        ".msg-voice-tts{",
        "body:not(.voice-notes-mode) .msg-voice-tts{display:none;}",
    ):
        assert needle in css, needle
    # The full-composer takeover is gone: voice mode only changes the primary
    # button, the toolbar stays as is.
    assert ".voice-record-btn" not in css
    assert "body.voice-notes-mode .composer-left{display:none" not in css
    # Text input and the send button stay usable in voice mode.
    assert "body.voice-notes-mode #msg{display:none" not in css
    assert "body.voice-notes-mode .composer-right{display:none" not in css


def test_ui_primary_button_becomes_recorder_only_when_nothing_to_send():
    ui = _src("ui.js")
    idx = ui.index("function getComposerPrimaryAction(){")
    body = ui[idx:ui.index("function _applyBusyComposerPlaceholder()", idx)]
    assert "voice-notes-recording" in body and "return 'recordStop'" in body
    assert "voice-notes-mode" in body and "return 'record'" in body
    assert "window._voiceNotesToggleRecord" in body
    # A pending clip/text keeps the send arrow: record only when idle and empty.
    assert body.index("if(hasContent) return 'send';") < body.index("return 'record';")
    icons_idx = ui.index("function _setComposerPrimaryButtonIcon(btn,action){")
    icons = ui[icons_idx:icons_idx + 3000]
    assert "record:" in icons and "recordStop:" in icons
    handle_idx = ui.index("async function handleComposerPrimaryAction(){")
    handle = ui[handle_idx:handle_idx + 900]
    assert "_voiceNotesToggleRecord" in handle
    assert "_pa==='record'||_pa==='recordStop'" in handle
    send_idx = ui.index("function updateSendBtn(){")
    send = ui[send_idx:send_idx + 3000]
    assert "btn.classList.toggle('recording',action==='recordStop');" in send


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
    assert "window._voiceNotesToggleRecord=_vnToggleRecord;" in boot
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
    body = boot[idx:idx + 900]
    assert "_vnAttachBlob(blob, recMime)" in body
    # Recording state is set on start and cleaned up afterwards; the primary
    # button is refreshed so it renders the stop square while recording.
    assert "document.body.classList.add('voice-notes-recording')" in boot
    assert "document.body.classList.remove('voice-notes-recording')" in boot
    assert "recStatus.hidden=false" in boot and "recStatus.hidden=true" in boot
    assert "updateSendBtn()" in boot


def test_phone_more_chevron_opens_secondary_chips_popup():
    html = _src("index.html")
    css = _src("style.css")
    boot = _src("boot.js")
    assert 'id="btnComposerMore"' in html
    assert html.index('id="btnComposerMore"') > html.index('id="composerToolsetsChip"')
    assert 'id="composerMorePopup"' in html
    assert ".composer-more-btn{display:none;}" in css
    assert ".composer-footer:not(.cf-more-open) .composer-left > .composer-reasoning-wrap" in css
    assert ".composer-footer:not(.cf-more-open) .provider-quota-chip" in css
    assert ".composer-footer.cf-more-open .composer-more-btn svg{transform:rotate(180deg);}" in css
    # Phone: only the chevron is visible (no tile background) and tapping it
    # opens a popup above the composer holding the secondary controls.
    assert ".composer-more-btn{box-sizing:border-box;position:sticky;right:0;background:transparent;border:none;" in css
    assert ".composer-footer.cf-more-open .composer-more-popup{display:flex;position:absolute;" in css
    assert "footer.classList.add('cf-more-open')" in boot
    assert "composerMorePopup" in boot
    # The popup is a dock of glyphs: labels stay hidden there too (the label text
    # remains in the DOM for aria/tooltip, same as the footer row).
    popup_idx = css.index(".composer-footer.cf-more-open .composer-more-popup")
    popup_css = css[popup_idx:css.index(".composer-more-btn svg{transition", popup_idx)]
    assert ".composer-more-popup .composer-model-label" in popup_css
    assert ".composer-more-popup .composer-toolsets-label{display:none!important;}" in popup_css
    assert "display:inline!important;" not in popup_css
    assert ".composer-more-popup .composer-workspace-chip{display:none!important;}" in popup_css


def test_phone_peak_pill_is_the_original_chip_and_gap_zero():
    css = _src("style.css")
    # The peak-spend chip keeps the extension's own horizontal pill styling.
    assert ".composer-right .ps-chip{box-sizing" not in css
    assert ".composer-right .ps-chip .ps-go{" not in css
    # Icons stay at their original size on phones (the enlargement was reverted);
    # only the send button is big.
    assert ".composer-footer .icon-btn svg,\n    .composer-footer .mic-btn svg{width:22px;height:22px;}" not in css
    assert ".composer-footer .composer-mobile-config-btn svg{width:32px;height:32px;}" not in css
    assert ".composer-right .ps-chip .ps-go,\n    .composer-right .ps-chip .ps-money{font-size:12px;}" not in css
    assert ".composer-footer .composer-left.composer-left{gap:0;}" in css
    # The context pie button must stay visible when the row is collapsed; model
    # chip and voice toggle live behind the more-chevron.
    hidden = css[css.index(".composer-footer:not(.cf-more-open)"):]
    hidden = hidden[:hidden.index("}")]
    assert ".composer-mobile-config-btn" not in hidden
    assert ".composer-model-wrap" in hidden
    assert "#btnVoiceToggle" in hidden


def test_composer_more_popup_closes_on_outside_click_and_escape():
    boot = _src("boot.js")
    assert "window.closeComposerMorePopup=closeMore" in boot
    assert "document.addEventListener('keydown',e=>{" in boot
    assert "closeComposerMorePopup" in _src("ui.js")


def test_phone_tap_haptics_in_boot():
    boot = _src("boot.js")
    assert "pointer:coarse" in boot
    assert "document.addEventListener('pointerdown',e=>{" in boot
    idx = boot.index("Telegram-style tap haptics")
    body = boot[idx:]
    assert "navigator.vibrate(" in body
    assert "t.id==='btnSend'?18:8" in body


def test_i18n_keys_parity_in_every_locale():
    i18n = _src("i18n.js")
    for key in I18N_KEYS:
        assert i18n.count(f"{key}:") >= 15, key
