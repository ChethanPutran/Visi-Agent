"""Holding the microphone writes the words in the box; sent, they are asked about what was on screen.

Runs the real app.js in headless Chrome, with a stand-in server, microphone and recorder.
"""
import json
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<video id="watchPlayer" class="hidden"></video><div id="chatContainer"></div>
<p id="momentChip" class="hidden"><span></span></p><p id="voiceMessage"></p>
<textarea id="chatInput"></textarea><button id="micBtn"></button><pre id="result"></pre>
<style>.hidden { display: none }</style>
<script>
const requests = [];
let stopped = 0;
window.fetch = (url, options) => {
  requests.push({url, body: typeof options.body === "string" ? JSON.parse(options.body) : [...options.body.keys()]});
  const data = url.endsWith("/transcribe") ? {text: "who is that"}
    : {answer: "A baker.", sources: [{video_id: "video-1", start: 72.4, end: 72.4}]};
  return Promise.resolve({json: () => Promise.resolve(data)});
};
window.marked = {parse: text => text};
window.DOMPurify = {sanitize: text => text};
navigator.mediaDevices.getUserMedia = () => Promise.resolve({getTracks: () => [{stop: () => stopped++}]});
window.MediaRecorder = class {
  state = "inactive";
  start() { this.state = "recording"; }
  stop() { this.state = "inactive"; this.ondataavailable({data: "sound"}); this.onstop(); }
};
</script>
<script>__APP_JS__</script>
<script>
window.onload = null;
VIDEO_ID = "video-1";
const tick = () => new Promise(done => setTimeout(done, 10));
(async () => {
  toggleWatch();
  Object.defineProperty(document.getElementById("watchPlayer"), "currentTime", {value: 72.4});
  const mic = document.getElementById("micBtn");
  mic.dispatchEvent(new Event("pointerdown")); await tick();
  mic.dispatchEvent(new Event("pointerup")); await tick();
  const written = document.getElementById("chatInput").value;
  const chip = document.querySelector("#momentChip span").textContent;
  const sentBeforeChecking = requests.length;
  await handleSendMessage();
  document.getElementById("result").textContent = JSON.stringify({
    requests, written, chip, sentBeforeChecking, stopped,
    reply: document.querySelector(".ai .message-content").firstChild.textContent,
    chipLeft: !document.getElementById("momentChip").classList.contains("hidden"),
  });
})();
</script>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    page = folder / "page.html"
    # No real server: a video that never loads, or one from a running API, must not decide the result
    script = APP_JS.read_text(encoding="utf-8").replace("http://localhost:8000", "about:invalid")
    page.write_text(PAGE.replace("__APP_JS__", script))
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))


def test_the_words_are_written_to_be_checked_before_anything_is_asked(shown: dict) -> None:
    assert shown["written"] == "who is that" and shown["sentBeforeChecking"] == 1
    assert shown["chip"] == "About the picture at 1:12"
    assert shown["stopped"] == 1  # the microphone is let go


def test_the_question_is_about_what_was_on_screen(shown: dict) -> None:
    ask = shown["requests"][1]
    assert ask["url"].endswith("/query/look")
    assert ask["body"]["sources"] == [{"video_id": "video-1", "start": 72.4, "end": 72.4}]
    assert shown["reply"] == "From the frames: A baker." and not shown["chipLeft"]
