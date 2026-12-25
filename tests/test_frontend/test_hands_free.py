"""Hands-free: speech is noticed, and only what follows the wake word is asked.

Runs the real handsfree.js in headless Chrome, with a stand-in server.
"""
import json
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<p id="voiceMessage"></p><textarea id="chatInput"></textarea><pre id="result"></pre>
<script>
const API_BASE = "about:invalid";
let heard = "", moment = null;
const asked = [];
window.fetch = () => Promise.resolve({json: () => Promise.resolve({text: heard})});
const onScreen = () => null, setMoment = m => moment = m;
const handleSendMessage = async () => asked.push({question: document.getElementById("chatInput").value, moment});
</script>
<script>__HANDS__</script>
<script>
// levels, one every half second
function run(levels) {
  const state = {started: 0}, steps = [];
  levels.forEach((level, i) => { const step = hearing(state, level, i / 2); if (step) steps.push([i / 2, step]); });
  return steps.slice(0, 1);
}
(async () => {
  const words = {};
  for (const text of ["Computer, when do we open?", "hey computer who ordered", "my computer is slow",
                      "When do we open?", "computer"]) {
    heard = text;
    await answerSpoken(new Blob(["x"]), {video_id: "v", at: 3});
    words[text] = afterWakeWord(text);
  }
  document.getElementById("result").textContent = JSON.stringify({
    words, asked,
    quiet: run(Array(10).fill(0.005)),
    spoken: run([0.005, 0.005, 0.2, 0.3, 0.2, 0.005, 0.005, 0.005, 0.005, 0.005]),
    noisyRoom: run([0.05, 0.05, 0.05, 0.05, 0.05, 0.05, 0.05, 0.05, 0.05, 0.05]),
  });
})();
</script>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    page = folder / "page.html"
    script = (APP_JS.parent / "handsfree.js").read_text(encoding="utf-8")
    page.write_text(PAGE.replace("__HANDS__", script), encoding="utf-8")
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))


def test_only_what_follows_the_wake_word_is_asked(shown: dict) -> None:
    assert shown["words"] == {"Computer, when do we open?": "when do we open?", "hey computer who ordered": "who ordered",
                              "my computer is slow": None, "When do we open?": None, "computer": ""}
    assert [a["question"] for a in shown["asked"]] == ["when do we open?", "who ordered"]
    assert shown["asked"][0]["moment"] == {"video_id": "v", "at": 3}


def test_an_utterance_ends_after_quiet_and_steady_noise_is_not_speech(shown: dict) -> None:
    assert shown["quiet"] == [[3.5, "renew"]] and shown["noisyRoom"] == [[3.5, "renew"]]
    assert shown["spoken"] == [[4, "finish"]]
