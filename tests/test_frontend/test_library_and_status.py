"""Library thumbnails, the Status and History tabs, and a page that does not scroll. Real page, in headless Chrome."""
import json
import re
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

FRONTEND = APP_JS.parents[2]
CHECK = """<pre id="result" style="display:none"></pre><script>
window.onload = null;
const videos = Array.from({length: 30}, (_, i) => ({id: `v${i}`, filename: `clip ${i}.mp4`, status: "uploaded",
  thumbnail_path: i ? `thumbnails/v${i}.jpg` : null}));
window.fetch = async () => ({ok: true, json: async () => ({videos})});
const state = (id, status, current_stage, at) => ({video_id: id, status, current_stage, progress: 0.5,
  updated_at: `2026-01-01T10:00:0${at}`, stages: []});
const ids = list => [...document.getElementById(list).children].map(c => c.dataset.videoId);
(async () => {
  await listVideos();
  renderStatus(state("old", "processed", "done", 1));
  renderStatus(state("new", "failed", "done", 5));
  renderStatus(state("waiting", "uploaded", "queued", 9));
  renderStatus(state("running", "processing", "transcribing", 2));
  renderStatus(state("untouched", "uploaded", "not_started", 3));
  const before = [ids("statusList"), ids("historyList"), document.getElementById("historyTab").textContent];
  renderStatus(state("running", "processed", "done", 9));
  const after = [ids("statusList"), ids("historyList")];
  showStatusTab("history");
  const shown = ["statusList", "historyList"].map(i => getComputedStyle(document.getElementById(i)).display !== "none");
  const list = document.getElementById("videoListContainer");
  document.getElementById("result").textContent = JSON.stringify({before, after, shown,
    pageScrolls: document.documentElement.scrollHeight > window.innerHeight,
    libraryScrolls: list.scrollHeight > list.clientHeight && list.getBoundingClientRect().bottom <= window.innerHeight,
    icons: document.querySelectorAll(".list-thumb-placeholder").length});
})();
</script></body>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    text = (FRONTEND / "templates" / "index.html").read_text(encoding="utf-8")
    text = re.sub(r"<script src=[^>]*></script>|<link[^>]*>", "", text)
    style = (FRONTEND / "static" / "css" / "style.css").read_text(encoding="utf-8")
    scripts = "".join(f"<script>{(APP_JS.parent / name).read_text(encoding='utf-8')}</script>"
                      for name in ("app.js", "evaluation.js", "settings.js"))
    text = text.replace("</head>", f"<style>{style}</style></head>").replace("</body>", scripts + CHECK)
    (folder / "page.html").write_text(text, encoding="utf-8")
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--window-size=1366,768", "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000",
         "--dump-dom", (folder / "page.html").as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result" style="display:none">')[1].split("</pre>")[0]))


def test_status_holds_what_is_processing_and_history_the_rest(shown: dict) -> None:
    assert shown["before"] == [["running", "waiting"], ["new", "old"], "History (2)"]
    assert shown["after"] == [["waiting"], ["running", "new", "old"]]  # the latest on top
    assert shown["shown"] == [False, True]


def test_long_lists_scroll_inside_the_page(shown: dict) -> None:
    assert not shown["pageScrolls"] and shown["libraryScrolls"]


def test_a_picture_that_cannot_load_leaves_the_icon(shown: dict) -> None:
    assert shown["icons"] == 30
