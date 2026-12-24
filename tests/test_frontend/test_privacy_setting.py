"""The page sends the chosen privacy setting and shows the saved one. Runs the real app.js in headless Chrome."""
import json
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

TEMPLATE = APP_JS.parents[2] / "templates" / "index.html"

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<input type="file" id="videoFile">
<select id="uploadPolicy"><option value="private">p</option><option value="text">t</option></select>
<select id="videoPolicy"><option value="private">p</option><option value="text">t</option></select>
<pre id="result"></pre>
<script>__APP_JS__</script>
<script>
window.onload = null;
Object.defineProperty(document.getElementById("videoFile"), "files",
                      {value: [new File(["x"], "t.mp4", {type: "video/mp4"})]});
const results = {calls: []};
let saved = "private", fail = false;
window.fetch = async (url, options = {}) => {
  const body = options.body instanceof FormData ? options.body.get("policy") : options.body;
  results.calls.push([options.method || "GET", url.split("/videos/")[1], body || null]);
  if (options.method === "PUT" && !fail) saved = JSON.parse(options.body).policy;
  return {ok: !(fail && options.method === "PUT"), json: async () => ({policy: saved, video_id: "v"})};
};
window.alert = text => results.calls.push(["alert", text]);
selectVideo = () => {}; listVideos = () => {};
(async () => {
  const select = document.getElementById("videoPolicy");
  document.getElementById("uploadPolicy").value = "text";
  await uploadVideo();
  VIDEO_ID = "v";
  select.value = "text"; await changePolicy();
  fail = true; select.value = "private"; await changePolicy();
  await new Promise(done => setTimeout(done, 100));
  results.shown = select.value;
  document.getElementById("result").textContent = JSON.stringify(results);
})();
</script>"""


@pytest.fixture(scope="module")
def results(tmp_path_factory: pytest.TempPathFactory) -> dict:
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


def test_upload_sends_the_chosen_setting(results: dict) -> None:
    assert results["calls"][0] == ["POST", "upload", "text"]


def test_change_is_saved(results: dict) -> None:
    assert ["PUT", "v/policy", json.dumps({"policy": "text"}, separators=(",", ":"))] in results["calls"]


def test_a_failed_change_shows_what_is_really_saved(results: dict) -> None:
    assert ["alert", "Could not change the privacy setting"] in results["calls"]
    assert results["shown"] == "text"


def test_page_starts_private() -> None:
    html = TEMPLATE.read_text(encoding="utf-8")
    for name in ("uploadPolicy", "videoPolicy"):
        options = html.split(f'id="{name}"')[1].split("</select>")[0]
        assert options.split('<option value="')[1].startswith("private")
