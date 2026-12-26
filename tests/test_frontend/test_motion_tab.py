"""The Motion tab asks for each point, sends the marks and shows the calls as text. Real motion.js, headless Chrome."""
import json
import subprocess
from html import unescape

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

EVALUATION_JS, MOTION_JS = APP_JS.parent / "evaluation.js", APP_JS.parent / "motion.js"

PAGE = """<!DOCTYPE html><meta charset="utf-8"><style>img {width: 400px; height: 200px; display: block}</style>
<div id="chatContainer"></div><select id="motionPack"></select><select id="motionVideo"></select>
<input id="motionStart" value="0"><input id="motionEnd" value=""><p id="motionAbout"></p><p id="motionAsk"></p>
<img id="motionPicture"><svg id="motionDrawing"></svg><button id="motionRun" disabled></button>
<div id="motionResults"></div><pre id="result"></pre>
<script>
const sent = [];
const pack = {name: "p", title: "<b>P</b>", description: "d", markings: [
  {name: "line", kind: "line", points: 2, ask: "Two ends of the line"},
  {name: "inside", kind: "point", points: 1, ask: "A spot inside"}]};
const report = {verdicts: [{says: "Out", outcome: "fault", why: "<img src=x>", time: 2}], seen: {ball: 0.5},
  version: 1, size: [640, 360], events: [{x: 0.5, y: 0.5}], tracks: {ball: [[0, 0.1, 0.1], [1, 0.2, 0.2]]},
  prediction: {path: [[1, 0.3, 0.3]], errors: [{ahead: 0.1, mean: 1.25}]}};
window.fetch = async (url, options) => {
  if (options) sent.push({url, body: JSON.parse(options.body)});
  const body = url.includes("/packs") ? {packs: [pack]} : url.includes("/list") ? {videos: [{id: "v1", filename: "a.mp4"}]}
    : report;
  return {ok: true, json: async () => body};
};
</script>
<script>__APP_JS__</script><script>__EVALUATION_JS__</script><script>__MOTION_JS__</script>
<script>
window.onload = null;
(async () => {
  await openMotion();
  const picture = document.getElementById("motionPicture");
  picture.onclick = markMotion;
  const click = (x, y) => {
    const area = picture.getBoundingClientRect();
    picture.dispatchEvent(new MouseEvent("click", {clientX: area.left + x, clientY: area.top + y}));
    return document.getElementById("motionAsk").textContent;
  };
  const asked = [document.getElementById("motionAsk").textContent, click(200, 0), click(200, 200), click(40, 100)];
  const ready = !document.getElementById("motionRun").disabled;
  await runMotion();
  document.getElementById("result").textContent = JSON.stringify({
    asked, ready, sent: sent[0],
    results: document.getElementById("motionResults").textContent,
    pictures: document.querySelectorAll("#motionResults img").length,
    drawn: document.querySelectorAll("#motionDrawing polyline").length,
  });
})();
</script>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    page = folder / "page.html"
    html = PAGE
    for mark, script in (("__APP_JS__", APP_JS), ("__EVALUATION_JS__", EVALUATION_JS), ("__MOTION_JS__", MOTION_JS)):
        html = html.replace(mark, script.read_text(encoding="utf-8"))
    page.write_text(html)
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))


def test_each_point_is_asked_for_in_turn(shown: dict) -> None:
    assert [a.split(":")[-1].strip() for a in shown["asked"]] == [
        "two ends of the line.", "two ends of the line.", "a spot inside.", "Marked. Press Judge."]
    assert shown["ready"]


def test_the_marks_are_sent_as_fractions_of_the_picture(shown: dict) -> None:
    assert shown["sent"]["url"].endswith("/motion/v1")
    assert shown["sent"]["body"]["markings"] == {"line": [[0.5, 0], [0.5, 1]], "inside": [[0.1, 0.5]]}


def test_calls_are_shown_as_text_and_the_paths_are_drawn(shown: dict) -> None:
    assert "Out: <img src=x>" in shown["results"] and shown["pictures"] == 0
    assert "1.3 pixels 0.1 s ahead" in shown["results"] or "1.2 pixels 0.1 s ahead" in shown["results"]
    assert shown["drawn"] == 3  # the marked line, the track and the predicted path
