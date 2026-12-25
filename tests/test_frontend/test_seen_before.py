"""Both pictures are shown for a match, names are shown as text, and a name can be saved.

Runs the real app.js in headless Chrome, with a stand-in server.
"""
import json
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<div id="chatContainer"></div><video id="watchPlayer"></video>
<div id="details" class="hidden"><h3 id="detailsTitle"></h3><div id="detailsBody"></div></div><pre id="result"></pre>
<script>
const requests = [];
window.fetch = (url, options) => {
  requests.push({url, body: JSON.parse(options.body)});
  const data = url.endsWith("/label") ? {label: "Kitchen"} : {verdict: "likely match", label: "<b>Hall</b>",
    matches: [{video_id: "video-1", name: "<i>a</i>.mp4", at: 65, score: 0.95, verdict: "likely match"}]};
  return Promise.resolve({ok: true, json: () => Promise.resolve(data)});
};
</script>
<script>__APP_JS__</script>
<script>
window.onload = null;
onScreen = () => ({video_id: "video-2", at: 12});
const body = document.getElementById("detailsBody");
seenBefore().then(async () => {
  body.querySelector("input").value = "Kitchen";
  await body.querySelector("button").onclick();
  document.getElementById("result").textContent = JSON.stringify({
    requests, injected: body.querySelectorAll("b, i").length, text: body.textContent,
    pictures: [...body.querySelectorAll("img")].map(i => i.getAttribute("src"))});
});
</script>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    page = folder / "page.html"
    script = APP_JS.read_text(encoding="utf-8").replace("http://localhost:8000", "about:invalid")
    page.write_text(PAGE.replace("__APP_JS__", script))
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))


def test_both_pictures_are_shown_and_names_stay_text(shown: dict) -> None:
    now, before = shown["pictures"]
    assert now.endswith("/videos/video-2/frame?at=12&width=640")
    assert before.endswith("/videos/video-1/frame?at=65&width=640")
    assert shown["injected"] == 0 and "<b>Hall</b>" in shown["text"] and "<i>a</i>.mp4 at 1:05" in shown["text"]


def test_a_name_is_saved_for_the_moment_on_screen(shown: dict) -> None:
    assert shown["requests"][1]["url"].endswith("/memory/label")
    assert shown["requests"][1]["body"] == {"video_id": "video-2", "at": 12, "label": "Kitchen"}
    assert "Saved." in shown["text"]
