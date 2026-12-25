"""A video in the library can be replaced with an edited file.

Runs the real app.js in headless Chrome, with a stand-in server.
"""
import json
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<div id="videoListContainer"></div><pre id="result"></pre>
<script>
const requests = [];
window.fetch = (url, options) => {
  requests.push({url, method: (options || {}).method || "GET", file: options?.body?.get("file").name});
  return Promise.resolve({ok: true, json: () => Promise.resolve({videos: []})});
};
window.confirm = () => true;
</script>
<script>__APP_JS__</script>
<script>
window.onload = null;
showStatusCounts = () => {};
const watched = [];
watchStatus = id => watched.push(id);
ALL_VIDEOS = [{id: "v1", filename: "a.mp4"}];
renderLibrary();
const buttons = document.querySelectorAll(".btn-replace").length;
replaceVideo(ALL_VIDEOS[0], new File(["x"], "edited.mp4")).then(() => {
  document.getElementById("result").textContent = JSON.stringify({buttons, request: requests[0], watched});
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


def test_the_new_file_is_sent_for_that_video(shown: dict) -> None:
    assert shown["buttons"] == 1
    assert shown["request"]["url"].endswith("/videos/v1/replace")
    assert (shown["request"]["method"], shown["request"]["file"]) == ("POST", "edited.mp4")


def test_the_new_processing_run_is_followed(shown: dict) -> None:
    assert shown["watched"] == ["v1"]
