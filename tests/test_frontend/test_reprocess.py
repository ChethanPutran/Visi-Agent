"""A processed video can be processed again, after asking; one that is waiting cannot. Real script, headless Chrome."""
import json
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<div id="videoInfo"></div><span id="videoId"></span><div id="chatContainer"></div><div id="videoListContainer"></div>
<div id="transcriptSection"><div id="transcriptOutput"></div></div><div id="summarySection"><div id="summaryOutput"></div></div>
<div id="statusSection"><button id="statusTab"></button><button id="historyTab"></button><p id="statusEmpty"></p>
<div id="statusList"></div><div id="historyList"></div></div>
<button id="processBtn"></button><button id="transcriptBtn"></button><button id="summaryBtn"></button>
<pre id="result"></pre><script>__APP_JS__</script>
<script>
window.onload = null;
window.setInterval = () => 0;
let state = {status: "processed", current_stage: "done"}, allow = false, posted = 0;
window.confirm = () => allow;
window.fetch = async (url, options) => {
  if (options) { posted++; return {ok: true, json: async () => ({success: true})}; }
  return {ok: true, json: async () => url.includes("/status")
    ? {video_id: "v1", progress: 1, updated_at: "2026-01-01T10:00:00", stages: [], ...state} : {history: []}};
};
const button = () => [document.getElementById("processBtn").textContent.trim(), document.getElementById("processBtn").disabled];
(async () => {
  await selectVideo("v1");
  const processed = button();
  await processVideo();
  const refused = posted;
  allow = true;
  await processVideo();
  const accepted = [posted, button()];
  state = {status: "uploaded", current_stage: "queued"};
  await selectVideo("v1");
  const waiting = button()[1];
  state = {status: "uploaded", current_stage: "not_started"};
  allow = false;
  await selectVideo("v1");
  await processVideo();  // a first run is not asked about
  document.getElementById("result").textContent = JSON.stringify({processed, refused, accepted, waiting, posted});
})();
</script>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    (folder / "page.html").write_text(PAGE.replace("__APP_JS__", APP_JS.read_text(encoding="utf-8")))
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom",
         (folder / "page.html").as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))


def test_a_processed_video_is_reprocessed_only_after_confirming(shown: dict) -> None:
    assert shown["processed"] == ["↻ Reprocess", False]
    assert shown["refused"] == 0
    assert shown["accepted"][0] == 1 and shown["accepted"][1][1]  # sent, and not to be pressed twice


def test_waiting_and_new_videos(shown: dict) -> None:
    assert shown["waiting"] is True
    assert shown["posted"] == 2
