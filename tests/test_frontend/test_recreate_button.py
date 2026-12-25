"""Recreate sends one part, shows the result with its frame, and nothing from a video can name an address.

Runs the real app.js in headless Chrome, with a stand-in server, Markdown reader and diagram library.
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
const requests = [], drawn = [], forbidden = [];
const unsafe = 'A@{ img: "https://example.invalid/x.png" }';
window.fetch = (url, options) => {
  requests.push({url, body: JSON.parse(options.body)});
  const content = `<pre><code class="language-mermaid">flowchart LR</code></pre>` +
    `<pre><code class="language-mermaid">${unsafe}</code></pre>`;
  const data = url.endsWith("/recreate") ? {content, at: 63.5}
    : {answer: "Bread.", sources: [{video_id: "video-2", start: 60, end: 70}]};
  return Promise.resolve({json: () => Promise.resolve(data)});
};
window.marked = {parse: text => text};
window.DOMPurify = {sanitize: (text, options) => { forbidden.push(options?.FORBID_TAGS); return text; }};
window.mermaid = {render: (id, source) => { drawn.push(source); return Promise.resolve({svg: "<svg></svg>"}); }};
</script>
<script>__APP_JS__</script>
<script>
window.onload = null;
ALL_VIDEOS = [{id: "video-2", filename: "loaf.mp4"}];  // with none, the app raises an alert
document.getElementById("chatInput").value = "what was made";
handleSendMessage().then(async () => {
  await [...document.querySelectorAll(".evidence button")].find(b => b.textContent === "Recreate").onclick();
  await new Promise(done => setTimeout(done));
  const reply = [...document.querySelectorAll(".ai .message-content")].at(-1);
  document.getElementById("result").textContent = JSON.stringify({
    request: requests[1], drawn, forbidden,
    diagrams: reply.querySelectorAll(".diagram").length,
    text: [...reply.querySelectorAll("code")].map(c => c.textContent),
    frame: reply.querySelector(".original-frame img").getAttribute("src"),
  });
});
</script>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    page = folder / "page.html"
    # No real server: a picture that never loads, or one from a running API, must not decide the result
    script = APP_JS.read_text(encoding="utf-8").replace("http://localhost:8000", "about:invalid")
    page.write_text(PAGE.replace("__APP_JS__", script))
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))


def test_one_part_is_sent_and_the_result_is_shown_with_its_frame(shown: dict) -> None:
    assert shown["request"]["url"].endswith("/query/recreate")
    assert shown["request"]["body"] == {"source": {"video_id": "video-2", "start": 60, "end": 70}, "video_id": None}
    assert shown["frame"].endswith("/videos/video-2/frame?at=63.5&width=1920")


def test_a_diagram_that_names_an_address_stays_as_text(shown: dict) -> None:
    assert shown["drawn"] == ["flowchart LR"] and shown["diagrams"] == 1
    assert shown["text"] == ['A@{ img: "https://example.invalid/x.png" }']


def test_answers_may_not_contain_pictures(shown: dict) -> None:
    assert shown["forbidden"] and all(tags == ["img"] for tags in shown["forbidden"])
