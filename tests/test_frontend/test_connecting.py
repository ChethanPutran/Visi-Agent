"""The page is covered until the backend answers, and loads nothing before that. Real page, in headless Chrome."""
import json
import re
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

FRONTEND = APP_JS.parents[2]
CHECK = """<pre id="result" style="display:none"></pre><script>
const asked = [], seen = [];
const shown = id => getComputedStyle(document.getElementById(id)).display !== "none";
let tries = 0;
window.fetch = async url => {
  asked.push(url.split("/api/v1/")[1]);
  if (url.endsWith("/health/health")) {
    seen.push([shown("connecting"), shown("connectingHint")]);
    if (++tries <= 16) throw new Error("refused");
  }
  return {ok: true, json: async () => ({videos: []})};
};
window.addEventListener("load", () => setTimeout(() => {
  document.getElementById("result").textContent = JSON.stringify(
    {tries, before: seen[0], late: seen[15], after: shown("connecting"), asked: asked.slice(15)});
}, 25000));
</script></body>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    text = (FRONTEND / "templates" / "index.html").read_text(encoding="utf-8")
    text = re.sub(r"<script src=[^>]*></script>|<link[^>]*>", "", text)
    style = (FRONTEND / "static" / "css" / "style.css").read_text(encoding="utf-8")
    script = f"<script>{APP_JS.read_text(encoding='utf-8')}</script>"
    text = text.replace("</head>", f"<style>{style}</style></head>").replace("</body>", script + CHECK)
    (folder / "page.html").write_text(text, encoding="utf-8")
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=40000", "--dump-dom",
         (folder / "page.html").as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result" style="display:none">')[1].split("</pre>")[0]))


def test_the_page_is_covered_until_the_backend_answers(shown: dict) -> None:
    assert shown["tries"] == 17
    assert shown["before"] == [True, False] and shown["late"] == [True, True]  # the hint comes after a while
    assert shown["after"] is False
    assert shown["asked"] == ["health/health", "health/health", "videos/list?limit=100&page=1"]  # nothing is loaded before
