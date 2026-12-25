"""Under an answer the page shows the parts of the videos it was given, with a picture of each.

Runs the real app.js in headless Chrome, with a stand-in server.
"""
import json
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<div id="chatContainer"></div><textarea id="chatInput"></textarea><pre id="result"></pre>
<script>
const sources = [{video_id: "video-2", start: 60, end: 70}];
window.fetch = () => Promise.resolve({json: () => Promise.resolve({answer: "Bread.", sources})});
window.marked = {parse: text => text};
window.DOMPurify = {sanitize: text => text};
</script>
<script>__APP_JS__</script>
<script>
window.onload = null;
ALL_VIDEOS = [{id: "video-2", filename: "<img src=x>.mp4"}];
document.getElementById("chatInput").value = "what was made";
handleSendMessage().then(() => {
  const links = [...document.querySelectorAll(".evidence a")];
  document.getElementById("result").textContent = JSON.stringify({
    links: links.map(a => [a.getAttribute("href"), a.textContent]),
    injected: document.querySelectorAll('img[src="x"]').length,
  });
});
</script>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    page = folder / "page.html"
    page.write_text(PAGE.replace("__APP_JS__", APP_JS.read_text(encoding="utf-8")))
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))


def test_each_part_links_to_its_picture_and_shows_its_time(shown: dict) -> None:
    [[link, caption]] = shown["links"]
    assert link.endswith("/videos/video-2/frame?at=65")
    assert caption == "<img src=x>.mp4 1:00\u20131:10"
    assert shown["injected"] == 0
