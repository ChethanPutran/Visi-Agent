"""Names, messages and errors are shown as text, never run as HTML. Runs the real app.js in headless Chrome."""
import json
import shutil
import subprocess
from html import unescape
from pathlib import Path

import pytest

APP_JS = Path(__file__).resolve().parents[2] / "frontend" / "static" / "js" / "app.js"
CHROME = shutil.which("google-chrome") or shutil.which("chromium")
ATTACK = "<img src=x onerror=\"window.attacked=true\"><b>name</b>.mp4"

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<div id="videoListContainer"></div><div id="chatContainer"></div>
<div id="statusSection"><div id="statusList"></div></div><pre id="result"></pre>
<script>
window.fetch = () => Promise.reject(new Error("no network in this test"));
window.marked = {parse: text => text};
window.DOMPurify = {sanitize: () => "<em>clean</em>"};
</script>
<script>__APP_JS__</script>
<script>
window.onload = null;
const attack = __ATTACK__;
const deleted = [];
deleteVideo = (id, event) => { event.stopPropagation(); deleted.push(id); };
let selected = null;
selectVideo = id => { selected = id; };
ALL_VIDEOS = [{id: "video-1", filename: attack, status: "processed"}];
renderLibrary();
appendMessage(attack, false);
const answer = appendMessage("*hi*", true);
renderStatus({video_id: "video-1", status: "failed", current_stage: "x", updated_at: "2026-01-01",
              progress: 0, error: attack});
document.querySelector(".btn-delete").click();
const selectedByDelete = selected;
document.querySelector(".video-name").click();
setTimeout(() => {
  document.getElementById("result").textContent = JSON.stringify({
    attacked: window.attacked === true,
    name: document.querySelector(".video-name").textContent,
    message: document.querySelector(".user .message-content").textContent,
    error: document.querySelector(".status-error").textContent.trim(),
    answer: answer.querySelector(".message-content").innerHTML,
    deleted, selectedByDelete, selected,
  });
}, 300);
</script>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    page = folder / "page.html"
    attack = json.dumps(ATTACK).replace("<", "\\u003c")
    page.write_text(PAGE.replace("__APP_JS__", APP_JS.read_text(encoding="utf-8")).replace("__ATTACK__", attack))
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))


def test_no_injected_script_runs(shown: dict) -> None:
    assert shown["attacked"] is False


@pytest.mark.parametrize("place", ["name", "message", "error"])
def test_text_is_shown_exactly(shown: dict, place: str) -> None:
    assert shown[place] == ATTACK


def test_answers_still_show_cleaned_markdown(shown: dict) -> None:
    assert shown["answer"] == "<em>clean</em>"


def test_library_buttons_still_work(shown: dict) -> None:
    assert shown["deleted"] == ["video-1"]
    assert shown["selectedByDelete"] is None
    assert shown["selected"] == "video-1"
