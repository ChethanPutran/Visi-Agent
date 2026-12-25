"""The library catches up when processing ends, and fits a narrow window. Real page, in headless Chrome."""
import json
import re
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

FRONTEND = APP_JS.parents[2]
# In a frame, because headless Chrome does not make a window narrower than about 500 pixels
CHECK = """<pre id="result" style="display:none"></pre><script>
window.onload = null;
let state = "uploaded";
window.fetch = async url => ({ok: true, json: async () => url.includes("/status")
  ? {video_id: "v", status: "processed", current_stage: "completed", progress: 1, updated_at: "2026-01-01T10:00:00",
     stages: []}
  : {videos: [{id: "v", filename: "a-rather-long-name-for-a-video-file.mp4", status: state}]}});
(async () => {
  await listVideos();
  state = "processed";
  watchStatus("v");
  setTimeout(() => {
    document.getElementById("result").textContent = JSON.stringify({
      tag: document.querySelector(".status-tag").textContent,
      width: document.documentElement.scrollWidth, window: window.innerWidth});
    parent.postMessage(document.getElementById("result").textContent, "*");
  }, 2500);
})();
</script></body>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    text = (FRONTEND / "templates" / "index.html").read_text(encoding="utf-8")
    text = re.sub(r"<script src=[^>]*></script>|<link[^>]*>", "", text)
    style = (FRONTEND / "static" / "css" / "style.css").read_text(encoding="utf-8")
    script = f"<script>{APP_JS.read_text(encoding='utf-8')}</script>"
    text = text.replace("</head>", f"<style>{style}</style></head>").replace("</body>", script + CHECK)
    (folder / "page.html").write_text(text, encoding="utf-8")
    (folder / "frame.html").write_text(
        '<iframe src="page.html" width="400" height="800"></iframe><pre id="out"></pre><script>'
        'onmessage = e => document.getElementById("out").textContent = e.data;</script>', encoding="utf-8")
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=8000", "--dump-dom",
         (folder / "frame.html").as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="out">')[1].split("</pre>")[0]))


def test_the_library_shows_the_state_after_processing(shown: dict) -> None:
    assert shown["tag"] == "processed"


def test_a_narrow_window_does_not_scroll_sideways(shown: dict) -> None:
    assert shown["window"] == 400 and shown["width"] <= 400
