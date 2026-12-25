"""A status card shows its call count and opens the details of the run. Real page, in headless Chrome."""
import json
import re
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, ATTACK, CHROME

FRONTEND = APP_JS.parents[2]
CHECK = """<pre id="result" style="display:none"></pre><script>
window.onload = null;
const attack = __ATTACK__;
const call = (error, tokens) => ({at: "2026-01-01T10:00:01", what: "transcript", model: "m", input_tokens: tokens,
  output_tokens: 1, seconds: 1.5, error});
const status = {video_id: "v1", status: "processed", current_stage: "completed", progress: 1,
  updated_at: "2026-01-01T10:00:09", calls: [call(null, 40), call("Not sent: limit", 0)],
  stages: [{stage: "transcription", start_time: "2026-01-01T10:00:00", progress: .3, message: "Listening"},
           {stage: "summarization", start_time: "2026-01-01T10:00:04", progress: .8, message: "Summing up"}]};
window.fetch = async () => ({ok: true, json: async () => ({video_id: "v1", name: "clip.mp4", policy: "full",
  file_size: 1048576, uploaded_at: "2026-01-01T09:00:00", status, summary: attack, chunks: {speech: 3},
  scenes: [{start: 0, end: 2, description: "a red door"}], sounds: [{start: 0, end: 10, sounds: ["Music", "Applause"]}], transcript: [{start: 0, end: 2, text: attack}]})});
(async () => {
  renderStatus(status);
  renderStatus({...status, video_id: "old", calls: null});
  const counts = [...document.querySelectorAll(".call-count")].map(e => e.textContent).sort();
  const panel = document.getElementById("details");
  const hidden = () => panel.classList.contains("hidden");
  const before = hidden();
  document.querySelector('[data-video-id="v1"]').click();
  await new Promise(done => setTimeout(done, 100));
  const body = document.getElementById("detailsBody").textContent;
  const open = !hidden();
  closeDetails();
  document.getElementById("result").textContent = JSON.stringify(
    {counts, before, open, after: hidden(), body, attacked: window.attacked === true});
})();
</script></body>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    text = (FRONTEND / "templates" / "index.html").read_text(encoding="utf-8")
    text = re.sub(r"<script src=[^>]*></script>|<link[^>]*>", "", text)
    check = CHECK.replace("__ATTACK__", json.dumps(ATTACK).replace("<", "\\u003c"))
    text = text.replace("</body>", f"<script>{APP_JS.read_text(encoding='utf-8')}</script>" + check)
    (folder / "page.html").write_text(text, encoding="utf-8")
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom",
         (folder / "page.html").as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result" style="display:none">')[1].split("</pre>")[0]))


def test_cards_show_the_calls_that_were_sent(shown: dict) -> None:
    assert shown["counts"] == ["Model calls: 1", "Model calls: not recorded"]


def test_clicking_a_card_opens_the_details_as_text(shown: dict) -> None:
    assert (shown["before"], shown["open"], shown["after"]) == (True, True, True)
    for part in ("Model calls: 1 sent, 40 tokens in, 1 out", "Not sent: limit", "Listening", "4.0 s", "a red door",
                 "Transcript: 1 segments", "Music, Applause", ATTACK):
        assert part in shown["body"]
    assert not shown["attacked"]
