"""The Evaluation tab runs the sample questions and scores them. Runs the real scripts in headless Chrome."""
import json
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_frontend.test_untrusted_text import APP_JS, ATTACK, CHROME

STATIC = APP_JS.parent
PAGE = """<!DOCTYPE html><meta charset="utf-8">
<button id="chatTab"></button><button id="evaluationTab"></button><div id="chatView"></div>
<div id="evaluationView" class="hidden">
<select id="evalMode"><option value="search"></option><option value="answer"></option><option value="judge"></option></select>
<button id="evalRunAll"></button><button id="evalStop"></button><span id="evalCalls"></span><span id="evalEstimate"></span><p id="evalMessage"></p>
<table><tbody id="evalVideos"></tbody></table><table><tbody id="evalScore"></tbody></table><table><tbody id="evalRetrieval"></tbody></table>
<table><tbody id="evalJudge"></tbody></table><table><tbody id="evalCosts"></tbody></table><table><tbody id="evalHistory"></tbody></table><div id="evalQuestions"></div>
</div><pre id="result"></pre>
<script>__APP_JS__</script><script>__EVALUATION_JS__</script>
<script>
window.onload = null;
const attack = __ATTACK__;
const overview = {history: [{started: "2026-01-02T03:04:05", mode: "judge", answer_model: "a:b", judge_model: "c:d",
    reasoning: "", shared_videos: 1, videos: 4, asked: 2, total: 34, passed: 1, checked: 2, correctness: 0.5,
    faithfulness: 1, hallucination_rate: 0, recall_at_5: null, mrr: 0.25, cost: null}], results: {search: {1: {lines_found: 1, lines_needed: 1, seconds: 1, excerpts: [], answer: null,
    verdict: null, search_ms: 5, calls: 0, tokens: 0, cost: 0}}}, calls_left: 7, judge_model: "ollama:small", answer_model: "airouter:q",
  answer_price: [1, 2], judge_price: null,
  videos: [{name: "a", video_id: "1", ready: true, policy: "text", words: 10, wrong: 1, chunks: 4, answer_lines: 2,
            split_lines: 1, missing_lines: 0}, {name: "b", ready: false}],
  questions: [{id: 0, kind: "one", question: "q0", expected: "e0"}, {id: 1, kind: "one", question: "q1", expected: "e1"}]};
const asked = [], confirms = [], runs = [];
let allow = false;
window.confirm = text => { confirms.push(text); return allow; };
window.fetch = async (url, options) => {
  if (!options) return {ok: true, json: async () => structuredClone(overview)};
  const body = JSON.parse(options.body);
  asked.push(`${body.mode} ${body.question_id}`);
  runs.push(body.run_id);
  const answered = body.mode !== "search";
  const at = {1: {hit: body.question_id ? 0 : 1, recall: 1, precision: 1, ndcg: 1}};
  const judged = body.mode !== "judge" ? null : {faithfulness: body.question_id ? 0.5 : 1, answer_relevance: 1,
    correctness: 1, context_relevance: 1, context_utilization: 1, completeness: 1, contradiction: false,
    unsupported: body.question_id ? [attack] : []};
  return {ok: true, json: async () => ({lines_found: body.question_id ? 0 : 1, lines_needed: 1, seconds: 0.1,
    excerpts: [{video: "a", start: 0, end: 5, text: attack}], answer: answered ? attack : null,
    verdict: answered ? "correct" : null, search_ms: body.question_id ? 30 : 10, answer_seconds: answered ? 2 : null,
    metrics: {reciprocal_rank: 1, at}, calls: answered ? (judged ? 2 : 1) : 0, tokens: answered ? 100 : 0,
    cost: !answered ? 0 : judged ? null : 0.001, judge: judged})};
};
const table = id => [...document.querySelectorAll(`#${id} tr`)].slice(1).map(r => [...r.cells].map(c => c.textContent));
const read = () => ({
  estimate: document.getElementById("evalEstimate").textContent,
  retrieval: table("evalRetrieval"), costs: table("evalCosts"), judged: table("evalJudge"),
  badges: [...document.querySelectorAll(".eval-badge")].map(e => e.textContent),
  score: [...document.querySelectorAll("#evalScore tr")].slice(1).map(r => [...r.cells].map(c => c.textContent)),
});
(async () => {
  showTab("evaluation");
  await loadEvaluation();
  const restored = read().badges;
  const history = table("evalHistory");
  await runAllQuestions();
  const search = read();
  const mode = document.getElementById("evalMode");
  mode.value = "judge"; showEvaluationResults();
  const unpriced = read().estimate;
  mode.value = "answer"; showEvaluationResults();
  const guess = read().estimate;
  await runAllQuestions();  // refused at the confirmation
  const refused = asked.length;
  allow = true;
  await runAllQuestions();
  const answer = read();
  mode.value = "judge"; showEvaluationResults();
  await runAllQuestions();
  setTimeout(async () => {
    const found = {
      restored, history, runIds: [runs[0] === runs[1], Boolean(runs[0])], search, refused, unpriced, guess, asked: asked.slice(0, 4), confirms: confirms.length, answer, judge: read(), attacked: window.attacked === true,
      shown: document.querySelector(".eval-answer").textContent,
      videos: [...document.querySelectorAll("#evalVideos tr")].slice(1).map(r => r.cells[1].textContent),
      chatHidden: document.getElementById("chatView").classList.contains("hidden"),
    };
    const kept = () => [Object.keys(RESULTS.search).length, Object.keys(RESULTS.answer).length, Object.keys(RESULTS.judge).length];
    const changes = [];
    overview.judge_model = "other:judge"; await loadEvaluation(); changes.push(kept());
    overview.answer_model = "other:answer"; await loadEvaluation(); changes.push(kept());
    mode.value = "answer"; showEvaluationResults();
    const afresh = read().estimate;
    mode.value = "judge"; showEvaluationResults();
    document.getElementById("result").textContent = JSON.stringify({...found, changes, afresh});
  }, 100);
})();
</script>"""


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    folder = tmp_path_factory.mktemp("page")
    page = folder / "page.html"
    page.write_text(PAGE.replace("__APP_JS__", APP_JS.read_text(encoding="utf-8"))
                    .replace("__EVALUATION_JS__", (STATIC / "evaluation.js").read_text(encoding="utf-8"))
                    .replace("__ATTACK__", json.dumps(ATTACK).replace("<", "\\u003c")))
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    return json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))


def test_search_results_are_scored(shown: dict) -> None:
    assert shown["search"]["badges"] == ["found 1 of 1 lines", "found 0 of 1 lines"]
    assert shown["search"]["score"] == [["Answered by one video", "1 of 2", "2"]]
    assert shown["videos"] == ["ready", "not uploaded"]
    assert shown["chatHidden"]


def test_gemini_is_only_asked_after_confirming(shown: dict) -> None:
    assert shown["refused"] == 2 and shown["confirms"] == 3
    assert shown["asked"] == ["search 0", "search 1", "answer 0", "answer 1"]
    assert shown["answer"]["badges"] == ["correct", "correct"]


def test_answers_are_shown_as_text(shown: dict) -> None:
    assert shown["shown"] == ATTACK and not shown["attacked"]


def test_standard_measures_are_averaged(shown: dict) -> None:
    assert shown["search"]["retrieval"] == [["1", "0.50", "1.00", "1.00", "1.00", "1.00"]]
    assert ["Search time", "p50 10 ms, p95 30 ms"] in shown["search"]["costs"]
    assert shown["search"]["judged"] == []
    assert ["Model calls", "4"] in shown["judge"]["costs"]
    assert ["Faithfulness", "0.75"] in shown["judge"]["judged"]
    assert ["Hallucination rate (unsupported claims)", "0.50"] in shown["judge"]["judged"]


def test_the_cost_is_estimated_before_and_reported_after(shown: dict) -> None:
    assert "costs nothing" in shown["search"]["estimate"]
    assert "no price for ollama:small" in shown["unpriced"]
    assert shown["guess"] == "Run all: roughly $0.0024, a guess from typical token counts."
    assert shown["answer"]["estimate"] == "Run all: about $0.0020, from 2 measured."
    assert ["Cost of these runs", "$0.0020"] in shown["answer"]["costs"]
    assert ["Cost of these runs", "unknown"] in shown["judge"]["costs"]


def test_changing_a_model_drops_the_results_it_did_not_produce(shown: dict) -> None:
    assert shown["changes"] == [[2, 2, 0], [2, 0, 0]]  # search uses no model
    assert shown["afresh"] == "Run all: roughly $0.0024, a guess from typical token counts."


def test_saved_results_are_shown_without_running_again(shown: dict) -> None:
    assert shown["restored"] == ["", "found 1 of 1 lines"]


def test_runs_are_listed_and_labelled(shown: dict) -> None:
    assert shown["history"] == [["2026-01-02 03:04", "Judge", "a:b, judged by c:d", "1 of 4", "2 of 34", "1 of 2",
                                 "0.50", "1.00", "0.00", "", "0.25", "unknown"]]
    assert shown["runIds"] == [True, True]  # both questions of one "Run all" carry the same label
