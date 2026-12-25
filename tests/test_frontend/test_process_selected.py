"""Ticked videos are queued together; finished and waiting ones are skipped. Runs the real app.js in headless Chrome."""
import json
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<div id="videoListContainer"></div><button id="processSelectedBtn" disabled></button><pre id="result"></pre>
<script>__APP_JS__</script>
<script>
window.onload = null;
const statuses = {
  fresh: {status: "uploaded", current_stage: "not_started"},
  failed: {status: "failed", current_stage: "failed"},
  done: {status: "processed", current_stage: "completed"},
  waiting: {status: "uploaded", current_stage: "queued"},
  broken: {status: "uploaded", current_stage: "not_started"},
  unticked: {status: "uploaded", current_stage: "not_started"},
};
const posted = [], watched = [], alerts = [], selected = [];
window.fetch = async (url, options = {}) => {
  const [id] = url.split("/videos/")[1].split("/");
  if (options.method !== "POST") return {ok: true, json: async () => statuses[id]};
  posted.push(id);
  return {ok: id !== "broken"};
};
window.alert = text => alerts.push(text);
watchStatus = id => watched.push(id);
selectVideo = id => selected.push(id);
ALL_VIDEOS = Object.keys(statuses).map(id => ({id, filename: `${id}.mp4`, status: "uploaded"}));
renderLibrary();
const button = document.getElementById("processSelectedBtn");
const before = button.disabled;
const boxes = [...document.querySelectorAll(".video-check")];
boxes.slice(0, 5).forEach(box => box.click());
const label = button.textContent;
renderLibrary();  // the list is drawn again while the user is choosing
const kept = [...document.querySelectorAll(".video-check")].filter(box => box.checked).length;
processSelected().then(() => {
  document.getElementById("result").textContent = JSON.stringify({
    before, label, kept, posted, watched, alerts, selected, after: button.disabled,
    left: [...document.querySelectorAll(".video-check")].filter(box => box.checked).length,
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


def test_ticking_enables_the_button_without_selecting_the_video(shown: dict) -> None:
    assert (shown["before"], shown["label"], shown["kept"]) == (True, "▶ Process selected (5)", 5)
    assert shown["selected"] == []


def test_only_videos_that_need_it_are_queued(shown: dict) -> None:
    assert shown["posted"] == ["fresh", "failed", "broken"]
    assert shown["watched"] == ["fresh", "failed"]
    assert shown["alerts"] == ["Skipped 2 already processed or queued.\nCould not start: broken.mp4"]
    assert (shown["left"], shown["after"]) == (0, True)
