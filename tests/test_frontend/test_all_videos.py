"""With no video selected, the page asks across all videos and shows the answer or the reason there is none.

Runs the real app.js in headless Chrome, with a stand-in server.
"""
import json
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<div id="videoListContainer"></div><div id="videoInfo"></div><div class="header-info"><h2>Chatting: x</h2></div>
<div id="chatContainer"></div><textarea id="chatInput"></textarea><input type="checkbox" id="citeSources"><pre id="result"></pre>
<script>
const requests = [];
const replies = [{answer: "Bread.\\n\\nVideos used: bread.mp4"}, {detail: "None of these videos has been processed yet."}];
window.fetch = (url, options) => {
  requests.push({url, body: JSON.parse(options.body)});
  return Promise.resolve({json: () => Promise.resolve(replies[requests.length - 1])});
};
window.marked = {parse: text => text};
window.DOMPurify = {sanitize: text => text};
</script>
<script>__APP_JS__</script>
<script>
window.onload = null;
localStorage.setItem("selectedVideo", "video-1");
ALL_VIDEOS = [{id: "video-1", filename: "a.mp4"}, {id: "video-2", filename: "b.mp4"}];
resetChat();
const send = async question => { document.getElementById("chatInput").value = question; await handleSendMessage(); };
// Click a video, then click it again
const clickRows = () => {
  selectVideo = id => { VIDEO_ID = id; renderLibrary(); };
  const click = () => { document.querySelector(".video-item").click(); return VIDEO_ID; };
  renderLibrary();
  return [click(), click()];
};
send("first").then(() => send("second")).then(async () => {
  const found = {
    requests,
    shown: [...document.querySelectorAll(".ai .message-content")].map(e => e.innerText),
    title: document.querySelector(".header-info h2").textContent,
    remembered: localStorage.getItem("selectedVideo"),
    rows: clickRows(),
  };
  document.getElementById("citeSources").checked = true;
  await send("third");
  document.getElementById("result").textContent = JSON.stringify(found);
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


def test_all_videos_are_asked(shown: dict) -> None:
    assert shown["requests"][0]["url"].endswith("/query/multi-video")
    assert shown["requests"][0]["body"] == {"question": "first", "video_ids": ["video-1", "video-2"]}
    assert (shown["title"], shown["remembered"]) == ("All videos", None)


def test_sources_are_asked_for_only_when_ticked(shown: dict) -> None:
    assert "cite_sources" not in shown["requests"][1]["body"]
    assert shown["requests"][2]["body"]["cite_sources"] is True


def test_the_answer_or_the_reason_is_shown(shown: dict) -> None:
    assert shown["shown"] == ["Bread.\n\nVideos used: bread.mp4", "None of these videos has been processed yet."]


def test_clicking_the_selected_video_again_unselects_it(shown: dict) -> None:
    assert shown["rows"] == ["video-1", None]
