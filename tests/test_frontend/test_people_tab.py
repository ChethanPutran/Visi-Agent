"""Names stay on screen only while the passphrase opens the database, and are shown as text.

Runs the real page code in headless Chrome, with a stand-in server.
"""
import json
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<input id="facePassphrase"><p id="peopleMessage"></p><table><tbody id="peopleList"></tbody></table>
<select id="faceVideo"><option value="video-2">a</option></select><div id="faceResults"></div><pre id="result"></pre>
<script>
const requests = [];
window.fetch = (url, options = {}) => {
  requests.push({url, secret: options.headers?.["X-Face-Passphrase"]});
  const wrong = options.headers?.["X-Face-Passphrase"] === "wrong%20words";
  const data = wrong ? {detail: "Not the passphrase."} : url.endsWith("/search")
    ? [{result: "likely match", name: "<b>Asha</b>", profile_id: "p1", score: 0.9, at: 61, times: [61],
        face: "data:image/jpeg;base64,AA=="}] : [];
  return Promise.resolve({ok: !wrong, json: () => Promise.resolve(data)});
};
const element = (tag, text, className) => { const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text; if (className) e.className = className; return e; };
</script>
<script>__APP_JS__</script>
<script>__PEOPLE_JS__</script>
<script>
window.onload = null;
const box = document.getElementById("facePassphrase"), results = document.getElementById("faceResults");
box.value = "pässword one";
searchFaces().then(async () => {
  const before = {text: results.textContent, bold: results.querySelectorAll("b").length};
  box.value = "wrong words";
  await loadPeople();
  document.getElementById("result").textContent = JSON.stringify({
    before, requests, after: results.textContent, message: document.getElementById("peopleMessage").textContent});
});
</script>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    page = folder / "page.html"
    script = APP_JS.read_text(encoding="utf-8").replace("http://localhost:8000", "about:invalid")
    people = (APP_JS.parent / "people.js").read_text(encoding="utf-8")
    page.write_text(PAGE.replace("__APP_JS__", script).replace("__PEOPLE_JS__", people), encoding="utf-8")
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))


def test_a_name_is_shown_as_text_and_the_passphrase_goes_in_a_header(shown: dict) -> None:
    assert "Likely match: <b>Asha</b>" in shown["before"]["text"] and shown["before"]["bold"] == 0
    assert shown["requests"][0]["secret"] == "p%C3%A4ssword%20one"


def test_a_wrong_passphrase_clears_the_names(shown: dict) -> None:
    assert shown["after"] == "" and shown["message"] == "Not the passphrase."
