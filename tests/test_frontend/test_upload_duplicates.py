"""What the page does when an upload is already in the library. Runs the real app.js in headless Chrome."""
import json
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<input type="file" id="videoFile"><pre id="result"></pre>
<script>__APP_JS__</script>
<script>
window.onload = null;
const file = new File(["x"], "talk.mp4", {type: "video/mp4"});
Object.defineProperty(document.getElementById("videoFile"), "files", {value: [file], configurable: true});
let calls, reply, answer;
window.fetch = async (url, options = {}) => {
  calls.push(`${options.method || "GET"} ${url.split("/videos/")[1]}`);
  return {ok: reply.status === 200, json: async () => reply.body};
};
window.alert = text => calls.push(`alert ${text}`);
window.confirm = () => { calls.push("confirm"); return answer; };
selectVideo = id => calls.push(`select ${id}`);
listVideos = () => {};
async function run(status, body, choice) {
  calls = []; reply = {status, body}; answer = choice;
  await uploadVideo();
  return calls;
}
const similar = {video_id: "new", duplicate: false, similar_video_id: "old", similar_filename: "a.mp4"};
(async () => {
  const results = {
    fresh: await run(200, {video_id: "new", duplicate: false}),
    same: await run(200, {video_id: "old", duplicate: true, message: "Already uploaded as a.mp4"}),
    useExisting: await run(200, similar, true),
    keepBoth: await run(200, similar, false),
    failed: await run(500, {detail: "disk full"}),
  };
  // Three files at once: the second fails, the others still go through
  Object.defineProperty(document.getElementById("videoFile"), "files", {
    value: ["a.mp4", "b.mp4", "c.mp4"].map(name => new File(["x"], name, {type: "video/mp4"}))});
  const replies = [{status: 200, body: {video_id: "a"}}, {status: 500, body: {detail: "disk full"}},
                   {status: 200, body: {video_id: "c"}}];
  calls = [];
  window.fetch = async () => {
    const next = replies.shift();
    calls.push("POST upload");
    return {ok: next.status === 200, json: async () => next.body};
  };
  await uploadVideo();
  results.several = calls;
  document.getElementById("result").textContent = JSON.stringify(results);
})();
</script>"""


@pytest.fixture(scope="module")
def calls(tmp_path_factory: pytest.TempPathFactory) -> dict:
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


@pytest.mark.parametrize(("case", "expected"), [
    ("fresh", ["POST upload", "select new"]),
    ("same", ["POST upload", "alert Already uploaded as a.mp4", "select old"]),
    ("useExisting", ["POST upload", "confirm", "DELETE new", "select old"]),
    ("keepBoth", ["POST upload", "confirm", "select new"]),
    ("failed", ["POST upload", "alert Upload failed: disk full"]),
    ("several", ["POST upload", "POST upload", "alert b.mp4: Upload failed: disk full", "POST upload", "select c"]),
])
def test_upload(calls: dict, case: str, expected: list[str]) -> None:
    assert calls[case] == expected
