"""The Settings tab picks a provider and model for each task. Runs the real scripts in headless Chrome."""
import json
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, CHROME

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<p id="settingsMessage"></p><table><tbody id="modelList"></tbody></table><table><tbody id="providerList"></tbody></table>
<input id="dailyCalls" type="number"><span id="callsLeft"></span><input id="providerName"><input id="providerUrl"><pre id="result"></pre>
<script>__APP_JS__</script><script>__EVALUATION_JS__</script><script>__SETTINGS_JS__</script>
<script>
window.onload = null;
const provider = (name, usable, built_in = true) => ({name, base_url: "", built_in, usable, key_name: `${name}_KEY`});
let state = {providers: [provider("airouter", true), provider("google", true), provider("mine", false, false)],
  tasks: {answer: {provider: "airouter", model: "a", reasoning: "", levels: ["none", "low"]},
          judge: {provider: "airouter", model: "a", reasoning: "low", levels: ["none", "low"]},
          vision: {provider: "", model: "", reasoning: "", levels: []}}};
const sent = [], limits = [];
window.fetch = async (url, options) => {
  const path = url.split("/settings/")[1];
  if (path === "limits") {
    if (options) limits.push(JSON.parse(options.body));
    return {ok: true, json: async () => ({daily_calls: options ? 150 : 50, calls_left: options ? 100 : 0})};
  }
  if (!options) {
    const name = `${path.split("/")[1]}-one`;
    return {ok: true, json: async () => path === "models" ? state : [{name, label: `${name} (price)`, levels: ["low", "high"]}]};
  }
  sent.push([options.method, path, options.body ? JSON.parse(options.body) : null]);
  return {ok: true, json: async () => state};
};
const get = id => document.getElementById(id);
(async () => {
  await loadModels();
  await new Promise(done => setTimeout(done, 50));
  const first = [...get("answerModel").options].map(o => o.textContent);
  const selected = [get("answerModel").value, get("visionModel").value];
  const disabled = [...get("answerProvider").options].map(o => o.disabled);
  const levels = id => [...get(id).options].map(o => o.value);
  const reasoning = [levels("answerReasoning"), get("judgeReasoning").value, get("visionReasoning").disabled];
  await saveModels();
  const unchanged = get("settingsMessage").textContent;
  get("answerReasoning").value = "low";
  await saveModels();
  const thought = sent.pop()[2];
  await new Promise(done => setTimeout(done, 50));
  get("judgeProvider").value = "google"; get("judgeProvider").onchange();
  await new Promise(done => setTimeout(done, 50));
  const offered = [...get("judgeModel").options].map(o => o.value);
  get("judgeModel").value = "google-one"; get("judgeModel").onchange();
  const forNewModel = [levels("judgeReasoning"), get("judgeReasoning").value];
  await saveModels();
  await new Promise(done => setTimeout(done, 50));
  get("answerModel").value = "__other__"; get("answerModel").onchange();
  const typing = !get("answerTyped").classList.contains("hidden");
  get("answerTyped").value = "typed/name";
  await saveModels();
  const typed = sent.pop()[2];
  const removeButtons = document.querySelectorAll("#providerList button");
  get("providerName").value = "mine"; get("providerUrl").value = "https://x/v1";
  await addProvider();
  const added = get("settingsMessage").textContent;
  await removeProvider("mine");
  await loadLimits();
  const before = [get("dailyCalls").value, get("callsLeft").textContent];
  get("dailyCalls").value = ""; await saveLimits();
  get("dailyCalls").value = "150"; await saveLimits();
  const limit = [before, limits, get("callsLeft").textContent];
  document.getElementById("result").textContent = JSON.stringify(
    {limit, reasoning, thought, forNewModel, disabled, unchanged, offered, first, selected, typing, typed, sent, added, removable: removeButtons.length});
})();
</script>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    page = folder / "page.html"
    text = PAGE
    for mark, script in (("__APP_JS__", "app.js"), ("__EVALUATION_JS__", "evaluation.js"),
                         ("__SETTINGS_JS__", "settings.js")):
        text = text.replace(mark, (APP_JS.parent / script).read_text(encoding="utf-8"))
    page.write_text(text)
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))


def test_each_task_has_its_own_provider_and_model(shown: dict) -> None:
    assert shown["disabled"] == [False, False, True]
    assert shown["unchanged"] == "Nothing was changed."
    assert shown["offered"] == ["", "google-one", "__other__"]
    assert shown["sent"][0] == ["PUT", "models", {"judge": {"provider": "google", "model": "google-one", "reasoning": ""}}]


def test_providers_can_be_added_and_removed(shown: dict) -> None:
    assert shown["removable"] == 1  # not the built-in ones
    assert shown["sent"][1:] == [["POST", "providers", {"name": "mine", "base_url": "https://x/v1"}],
                                 ["DELETE", "providers/mine", None]]
    assert shown["added"] == "Added. Put mine_KEY in the env file, then open this tab again."


def test_the_model_is_picked_from_a_list_or_typed(shown: dict) -> None:
    # The model in use stays listed even though the provider did not offer it
    assert shown["first"] == ["Choose a model", "a", "airouter-one (price)", "Other: type a name"]
    assert shown["selected"] == ["a", ""]
    assert shown["typing"] and shown["typed"]["answer"] == {"provider": "airouter", "model": "typed/name", "reasoning": ""}


def test_reasoning_offers_what_the_chosen_model_takes(shown: dict) -> None:
    assert shown["reasoning"] == [["", "none", "low"], "low", True]
    assert shown["thought"] == {"answer": {"provider": "airouter", "model": "a", "reasoning": "low"}}
    assert shown["forNewModel"] == [["", "low", "high"], ""]  # the old model's level is not carried over


def test_the_daily_limit_is_shown_and_saved(shown: dict) -> None:
    assert shown["limit"] == [["50", "0 left today"], [{"daily_calls": 150}], "100 left today"]  # "" is not sent
