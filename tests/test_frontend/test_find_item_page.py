"""A box is drawn on the picture on screen, and nothing is sent until the button is pressed.

Runs the real app.js in headless Chrome, with a stand-in server.
"""
import json
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<style>.item-stage { position: relative; display: inline-block; } .item-stage img { width: 400px; height: 200px; }
.hidden { display: none; }</style>
<div id="chatContainer"></div><video id="watchPlayer" class="hidden"></video><button id="findItemBtn"></button>
<div id="details" class="hidden"><h3 id="detailsTitle"></h3><div id="detailsBody"></div></div><pre id="result"></pre>
<script>
const requests = [];
window.fetch = (url, options) => {
  requests.push({url, body: JSON.parse(options.body)});
  return Promise.resolve({ok: true, json: () => Promise.resolve({
    description: "<img src=x>A red dress", search: "red dress", picture: "data:image/jpeg;base64,AA==",
    links: [{name: "Google Shopping", url: "https://www.google.com/search?tbm=shop&q=red+dress"}]})});
};
</script>
<script>__APP_JS__</script>
<script>
window.onload = null;
onScreen = () => ({video_id: "video-2", at: 42.5});
findItem();
const stage = document.querySelector(".item-stage"), send = document.querySelector("#detailsBody button");
const area = stage.querySelector("img").getBoundingClientRect();
const at = (x, y) => ({clientX: area.left + x, clientY: area.top + y, preventDefault() {}});
stage.setPointerCapture = () => {};  // there is no real pointer
const before = {disabled: send.disabled, requests: requests.length};
stage.onpointerdown(at(300, 150));  // dragged up and to the left, past the edge
stage.onpointermove(at(100, 50));
stage.onpointerup(at(100, -40));
send.onclick().then(async () => {
  const previewed = requests.map(r => r.url);
  await [...document.querySelectorAll("#detailsBody button")].at(-1).onclick();
  const link = document.querySelector("#detailsBody a");
  document.getElementById("result").textContent = JSON.stringify({
    before, previewed, requests, href: link.href, rel: link.rel,
    injected: document.querySelectorAll("#detailsBody p img").length,
    text: document.querySelector("#detailsBody").textContent,
  });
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


def test_nothing_is_sent_until_the_picture_has_been_seen_and_confirmed(shown: dict) -> None:
    assert shown["before"] == {"disabled": True, "requests": 0}
    [preview] = shown["previewed"]
    assert preview.endswith("/query/find-item/preview")
    _, request = shown["requests"]
    assert request["url"].endswith("/query/find-item")
    assert request["body"]["video_id"] == "video-2" and request["body"]["at"] == 42.5
    assert request["body"]["box"] == pytest.approx({"x": 0.25, "y": 0.0, "width": 0.5, "height": 0.75}, abs=0.01)


def test_the_reply_is_shown_as_text_with_safe_links(shown: dict) -> None:
    assert shown["injected"] == 0 and "<img src=x>A red dress" in shown["text"]
    assert shown["href"] == "https://www.google.com/search?tbm=shop&q=red+dress"
    assert shown["rel"] == "noopener noreferrer"
