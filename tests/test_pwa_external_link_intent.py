"""External links in the installed Android PWA must reach the OS, not vanish.

In a standalone Android PWA (Chrome/Chromium), a `target="_blank"` anchor to
another origin is resolved inside the app shell and the tap can land on
nothing: the link is styled and alive, the click opens no page. The tap is
routed through an Android `intent://` URI instead, which the OS intent
dispatcher hands to the default browser (or the app that owns the link).
Only standalone + Android + external http(s) is affected; everything else
stays a plain anchor.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent.resolve()
BOOT_JS = (REPO_ROOT / "static" / "boot.js").read_text(encoding="utf-8")
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node not on PATH")

_DRIVER_SRC = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');

function extractFunc(name) {
  const re = new RegExp('function\\s+' + name + '\\s*\\(');
  const start = src.search(re);
  if (start < 0) throw new Error(name + ' not found');
  let i = src.indexOf('{', start);
  let depth = 1; i++;
  while (depth > 0 && i < src.length) {
    if (src[i] === '{') depth++;
    else if (src[i] === '}') depth--;
    i++;
  }
  return src.slice(start, i);
}

global.window = { matchMedia: () => ({ matches: false }) };
// Node >=21 ships a read-only global navigator; define a writable one.
Object.defineProperty(global, 'navigator', { value: { userAgent: '' }, configurable: true, writable: true });
global.location = { href: 'https://asus.hippo-menkalinan.ts.net:8787/', origin: 'https://asus.hippo-menkalinan.ts.net:8787' };

// eval() here is the established function-slicing harness (see
// test_obsidian_deeplink_chat_links.py): the extracted source is this repo's
// own static/boot.js, never user input.
eval(extractFunc('_isStandalonePwa'));
eval(extractFunc('_androidPwaIntentHref'));

const ANDROID = 'Mozilla/5.0 (Linux; Android 15; OnePlus 12) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Mobile Safari/537.36';
const DESKTOP = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36';
const HERE = 'https://asus.hippo-menkalinan.ts.net:8787/';

let buf = '';
process.stdin.on('data', c => { buf += c; });
process.stdin.on('end', () => {
  const cases = JSON.parse(buf);
  const out = [];
  for (const c of cases) {
    global.navigator.userAgent = c.ua;
    global.window.matchMedia = () => ({ matches: !!c.standalone });
    global.location.href = c.page || HERE;
    global.location.origin = new URL(global.location.href).origin;
    out.push(_androidPwaIntentHref(c.href));
  }
  process.stdout.write(JSON.stringify(out));
});
"""

MAPS = (
    "https://www.google.com/maps/dir/?api=1&origin=Bassano+Romano,+VT"
    "&destination=Bassano+Romano,+VT&waypoints=Caldara+di+Manziana|Manziana,+RM"
    "|Santa+Severa,+Santa+Marinella&travelmode=driving"
)
ANDROID = (
    "Mozilla/5.0 (Linux; Android 15; OnePlus 12) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0 Mobile Safari/537.36"
)
DESKTOP = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/140.0 Safari/537.36"


@pytest.fixture(scope="module")
def driver(tmp_path_factory):
    path = tmp_path_factory.mktemp("pwa_intent") / "driver.js"
    path.write_text(_DRIVER_SRC, encoding="utf-8")
    return str(path)


def _intents(driver: str, cases: list[dict]) -> list[str | None]:
    proc = subprocess.run(
        [NODE, driver, str(REPO_ROOT / "static" / "boot.js")],
        input=json.dumps(cases),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_android_standalone_external_link_becomes_intent(driver):
    [got] = _intents(driver, [{"ua": ANDROID, "standalone": True, "href": MAPS}])
    assert got is not None
    assert got.startswith("intent://www.google.com/maps/dir/?api=1&origin=")
    assert got.endswith("#Intent;scheme=https;action=android.intent.action.VIEW;end")
    # the pipes of the Maps waypoints survive untouched for the intent parser
    assert "waypoints=Caldara+di+Manziana|Manziana,+RM|Santa+Severa,+Santa+Marinella" in got


@pytest.mark.parametrize(
    "case",
    [
        {"ua": DESKTOP, "standalone": True, "href": MAPS},
        {"ua": ANDROID, "standalone": False, "href": MAPS},
        {"ua": ANDROID, "standalone": True, "href": "https://asus.hippo-menkalinan.ts.net:8787/session/abc"},
        {"ua": ANDROID, "standalone": True, "href": "/session/abc"},
        {"ua": ANDROID, "standalone": True, "href": "mailto:someone@example.com"},
    ],
)
def test_only_external_https_in_android_standalone_is_rewritten(driver, case):
    assert _intents(driver, [case]) == [None]


def test_fragment_is_percent_encoded_before_the_intent_directive(driver):
    [got] = _intents(driver, [{"ua": ANDROID, "standalone": True,
                               "href": "https://example.com/a?x=1#frag"}])
    assert got == (
        "intent://example.com/a?x=1%23frag"
        "#Intent;scheme=https;action=android.intent.action.VIEW;end"
    )


def test_boot_js_carries_the_click_handler_and_the_standalone_guard():
    assert "_androidPwaIntentHref" in BOOT_JS
    assert "display-mode: standalone" in BOOT_JS
    assert "closest('a[href]')" in BOOT_JS
    assert "intent://" in BOOT_JS
