"""A reply that arrives after another video was chosen is dropped, and a live session the server has lost ends.

Runs the real app.js and live.js in headless Chrome, with a stand-in server.
"""
import json
import subprocess
from html import unescape

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

LIVE_JS = APP_JS.parent / "live.js"

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<div id="chatContainer"></div><div id="summarySection" class="hidden"><div id="summaryOutput"></div></div>
<div id="transcriptSection" class="hidden"><pre id="transcriptOutput"></pre></div>
<video id="livePreview"></video><button id="liveStart" disabled></button><button id="liveStop"></button>
<p id="liveMessage"></p><pre id="result"></pre>
<script>
const later = (ms, status, body) => new Promise(done => setTimeout(
  () => done({ok: status < 400, status, json: () => Promise.resolve(body)}), ms));
window.fetch = url => {
  if (url.includes("/live/")) return later(10, 404, {detail: "That session has ended."});
  const slow = url.includes("first") ? 100 : 10;
  const name = url.includes("first") ? "first" : "second";
  if (url.includes("/history/")) return later(slow, 200, {history: [{role: "user", content: name}]});
  return later(slow, 200, url.includes("/summary") ? {summary: name} : name);
};
window.marked = {parse: text => text};
window.DOMPurify = {sanitize: text => text};
</script>
<script>__APP_JS__</script>
<script>__LIVE_JS__</script>
<script>
window.onload = null;
(async () => {
  const stale = [];
  for (const load of [() => loadChatHistory(VIDEO_ID), fetchSummary, fetchTranscript]) {
    VIDEO_ID = "first";
    const first = load();
    VIDEO_ID = "second";
    await Promise.all([first, load()]);
  }
  let released = false;
  LIVE = {id: "gone", stream: {getTracks: () => [{stop: () => { released = true; }}]},
          recorder: {state: "inactive"}};
  await refreshLive(LIVE);
  document.getElementById("result").textContent = JSON.stringify({
    chat: document.getElementById("chatContainer").textContent,
    summary: document.getElementById("summaryOutput").textContent,
    transcript: document.getElementById("transcriptOutput").textContent,
    live: {ended: LIVE === null, released, canStart: !document.getElementById("liveStart").disabled,
           message: document.getElementById("liveMessage").textContent},
  });
})();
</script>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    page = folder / "page.html"
    page.write_text(PAGE.replace("__APP_JS__", APP_JS.read_text(encoding="utf-8"))
                    .replace("__LIVE_JS__", LIVE_JS.read_text(encoding="utf-8")))
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))


@pytest.mark.parametrize("panel", ["chat", "summary", "transcript"])
def test_only_the_chosen_video_is_shown(shown: dict, panel: str) -> None:
    assert "second" in shown[panel] and "first" not in shown[panel]


def test_a_session_the_server_lost_lets_the_camera_start_again(shown: dict) -> None:
    assert shown["live"] == {"ended": True, "released": True, "canStart": True, "message": "That session has ended."}
