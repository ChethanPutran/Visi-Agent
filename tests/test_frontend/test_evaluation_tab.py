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
<table><tbody id="evalVideos"></tbody></table><table><tbody id="evalProcessing"></tbody></table><table><tbody id="evalScore"></tbody></table><table><tbody id="evalRetrieval"></tbody></table>
<table><tbody id="evalJudge"></tbody></table><table><tbody id="evalEndToEnd"></tbody></table><table><tbody id="evalContext"></tbody></table><table><tbody id="evalCosts"></tbody></table><table><tbody id="evalHistory"></tbody></table><div id="evalQuestions"></div>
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
            split_lines: 1, missing_lines: 0, frames: 3, shown_needed: 2, shown_found: 1}, {name: "b", ready: false}],
  questions: [{id: 0, kind: "one", question: "q0", expected: "e0"}, {id: 1, kind: "one", question: "q1", expected: "e1"}]};
const asked = [], confirms = [];
let run = null, polls = 0;
let allow = false;
window.confirm = text => { confirms.push(text); return allow; };
const answer = async (url, options) => {
  if (url.includes("/evaluation/runs")) {
    if (options?.method === "POST") {
      const {mode} = JSON.parse(options.body);
      const results = {};
      for (const id of [0, 1]) results[id] = await (await answer("run", {body: JSON.stringify({question_id: id, mode})})).json();
      run = {run_id: "r", mode, total: 2, running: true, stopped: false, error: null, failed_question: null, results};
    } else if (run && !options) {
      polls++;
      run = {...run, running: false};
    }
    return {ok: true, json: async () => structuredClone(run)};
  }
  if (!options) return {ok: true, json: async () => structuredClone(overview)};
  const body = JSON.parse(options.body);
  asked.push(`${body.mode} ${body.question_id}`);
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
window.fetch = answer;
const table = id => [...document.querySelectorAll(`#${id} tr`)].slice(1).map(r => [...r.cells].map(c => c.textContent));
const read = () => ({
  estimate: document.getElementById("evalEstimate").textContent,
  retrieval: table("evalRetrieval"), costs: table("evalCosts"), judged: table("evalJudge"), endToEnd: table("evalEndToEnd"), context: table("evalContext"),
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
      restored, history, polls, search, refused, unpriced, guess, asked: asked.slice(0, 4), confirms: confirms.length, answer, judge: read(), attacked: window.attacked === true,
      shown: document.querySelector(".eval-answer").textContent,
      videos: [...document.querySelectorAll("#evalVideos tr")].slice(1).map(r => r.cells[1].textContent),
      processing: table("evalProcessing"),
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
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=15000", "--dump-dom", page.as_uri()],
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


def test_runs_are_listed(shown: dict) -> None:
    assert shown["history"] == [["2026-01-02 03:04", "Judge", "a:b, judged by c:d", "1 of 4", "2 of 34", "1 of 2",
                                 "0.50", "", "0.25", "1.00", "0.00", "unknown"]]


def test_a_run_is_followed_to_its_end(shown: dict) -> None:
    assert shown["polls"] >= 3  # one for each of the three runs


def test_a_reload_picks_up_a_run_that_is_still_going(tmp_path: Path) -> None:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    script = """<script>
window.onload = null;
const found = {lines_found: 1, lines_needed: 1, seconds: 1, excerpts: [], answer: null, verdict: null, search_ms: 5,
  calls: 0, tokens: 0, cost: 0};
const run = results => ({run_id: "r", mode: "search", total: 2, running: Object.keys(results).length < 2, stopped: false,
  error: null, failed_question: null, results});
let polls = 0, started = 0;
const during = [];
window.fetch = async (url, options) => {
  if (options) started++;
  if (url.includes("/runs/current")) return {ok: true, json: async () => {
    if (polls++) during.push([document.getElementById("evalRunAll").disabled, document.getElementById("evalMessage").textContent]);
    return run(polls > 1 ? {0: found, 1: found} : {0: found});
  }};
  return {ok: true, json: async () => ({videos: [], history: [], results: {}, calls_left: 5, judge_model: "j",
    questions: [{id: 0, kind: "one", question: "q0", expected: "e"}, {id: 1, kind: "one", question: "q1", expected: "e"}]})};
};
(async () => {
  await loadEvaluation();
  await new Promise(done => setTimeout(done, 3000));
  document.getElementById("result").textContent = JSON.stringify({started, during,
    badges: [...document.querySelectorAll(".eval-badge")].map(e => e.textContent),
    free: !document.getElementById("evalRunAll").disabled});
})();
</script>"""
    start = PAGE.index("<script>\nwindow.onload = null;")
    page = tmp_path / "page.html"
    page.write_text(PAGE[:start].replace("__APP_JS__", APP_JS.read_text(encoding="utf-8"))
                    .replace("__EVALUATION_JS__", (STATIC / "evaluation.js").read_text(encoding="utf-8")) + script)
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={tmp_path / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=10000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    seen = json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))
    assert seen["started"] == 0  # nothing is run again
    assert seen["during"][0] == [True, "Running question 2 of 2... You can reload or leave this page."]
    assert seen["badges"] == ["found 1 of 1 lines"] * 2 and seen["free"]


def test_continue_is_offered_and_asks_only_to_finish(tmp_path: Path) -> None:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    script = """<script>
window.onload = null;
const posted = [];
window.confirm = text => { posted.push(text); return true; };
window.fetch = async (url, options) => {
  if (options) posted.push(JSON.parse(options.body));
  if (url.includes("/runs")) return {ok: true, json: async () => null};
  return {ok: true, json: async () => ({videos: [], history: [], results: {}, calls_left: 76, judge_model: "j",
    resumable: {judge: 26}, questions: [], answer_price: null, judge_price: null})};
};
(async () => {
  await loadEvaluation();
  const button = document.getElementById("evalContinue");
  const before = button.classList.contains("hidden");
  document.getElementById("evalMode").value = "judge"; showEvaluationResults();
  const label = button.textContent, shown = !button.classList.contains("hidden");
  button.click();
  await new Promise(done => setTimeout(done, 100));
  document.getElementById("result").textContent = JSON.stringify({before, label, shown, posted});
})();
</script>"""
    start = PAGE.index("<script>\nwindow.onload = null;")
    markup = PAGE[:start].replace('<button id="evalStop">',
                                  '<button id="evalContinue" class="hidden" onclick="runAllQuestions(true)"></button>'
                                  '<button id="evalStop">')
    style = "<style>.hidden{display:none}</style>"
    page = tmp_path / "page.html"
    page.write_text(style + markup.replace("__APP_JS__", APP_JS.read_text(encoding="utf-8"))
                    .replace("__EVALUATION_JS__", (STATIC / "evaluation.js").read_text(encoding="utf-8")) + script)
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={tmp_path / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    seen = json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))
    assert (seen["before"], seen["shown"], seen["label"]) == (True, True, "Continue (26 left)")
    assert "up to 52 model calls" in seen["posted"][0]
    assert seen["posted"][1] == {"mode": "judge", "resume": True}


def test_clicking_a_run_shows_its_details_and_clicking_another_shows_that_one(tmp_path: Path) -> None:
    if CHROME is None:
        pytest.skip("Chrome or Chromium is not installed")
    script = """<script>
window.onload = null;
const summary = id => ({id, started: `2026-01-0${id}T03:04:05`, mode: "answer", answer_model: "a:b", judge_model: "",
  reasoning: "", shared_videos: 1, videos: 1, asked: 1, total: 2, passed: 1, checked: 1, cost: 0});
const result = answer => ({lines_found: 1, lines_needed: 1, seconds: 1, search_ms: 5, calls: 1, tokens: 9, cost: 0,
  excerpts: [], answer, verdict: "correct"});
window.fetch = async url => ({ok: true, json: async () => {
  if (url.includes("/history/")) {
    const id = url.split("/").pop();
    return {run: summary(id), results: {[id - 1]: result(`answer of run ${id}`)}};
  }
  if (url.includes("/runs")) return null;
  return {videos: [], history: [summary("2"), summary("1")], results: {}, calls_left: 5, judge_model: "j",
    questions: [{id: 0, kind: "one", question: "q0", expected: "e"}, {id: 1, kind: "one", question: "q1", expected: "e"}]};
}});
const look = () => ({
  banner: document.getElementById("evalShowing").classList.contains("hidden")
    ? "" : document.getElementById("evalShowingText").textContent,
  badges: [...document.querySelectorAll(".eval-badge")].map(e => e.textContent),
  answers: [...document.querySelectorAll(".eval-answer")].map(e => e.textContent),
  selected: [...document.querySelectorAll("#evalHistory tr")].map(r => r.classList.contains("selected")),
});
(async () => {
  await loadEvaluation();
  const seen = [];
  for (const row of [1, 2]) {
    document.querySelectorAll("#evalHistory tr")[row].click();
    await new Promise(done => setTimeout(done, 100));
    seen.push(look());
  }
  showLatest();
  seen.push(look());
  document.getElementById("result").textContent = JSON.stringify(seen);
})();
</script>"""
    start = PAGE.index("<script>\nwindow.onload = null;")
    markup = PAGE[:start].replace('<pre id="result">',
                                  '<p id="evalShowing" class="hidden"><span id="evalShowingText"></span></p><pre id="result">')
    page = tmp_path / "page.html"
    page.write_text(markup.replace("__APP_JS__", APP_JS.read_text(encoding="utf-8"))
                    .replace("__EVALUATION_JS__", (STATIC / "evaluation.js").read_text(encoding="utf-8")) + script)
    dom = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={tmp_path / 'profile'}",
         "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=60,
    ).stdout
    second, first, latest = json.loads(unescape(dom.split('<pre id="result">')[1].split("</pre>")[0]))
    assert second["answers"] == ["answer of run 2"] and second["badges"] == ["not asked", "correct"]
    assert "2026-01-02" in second["banner"] and second["selected"] == [False, True, False]
    assert first["answers"] == ["answer of run 1"] and first["badges"] == ["correct", "not asked"]
    assert "2026-01-01" in first["banner"] and first["selected"] == [False, False, True]
    assert latest == {"banner": "", "badges": ["", ""], "answers": [], "selected": [False, False, False]}


def test_measures_are_grouped_by_what_they_judge(shown: dict) -> None:
    names = lambda rows: [row[0] for row in rows]
    assert names(shown["judge"]["endToEnd"]) == ["Correctness", "Completeness"]
    assert names(shown["judge"]["judged"]) == ["Faithfulness", "Answer relevance", "Context used",
                                               "Hallucination rate (unsupported claims)", "Contradiction rate"]
    assert shown["judge"]["context"] == [["Needed lines that were sent", "1 of 2"],
                                         ["Questions sent every line they need", "1 of 2"], ["Context relevance", "1.00"]]
    assert shown["search"]["endToEnd"] == [] and names(shown["search"]["context"]) == names(shown["judge"]["context"])[:2]


def test_what_processing_lost_is_measured(shown: dict) -> None:
    assert shown["processing"] == [["Videos ready", "1 of 2"], ["Transcript words wrong (word error rate)", "1 of 10 (10%)"],
                                   ["Answer lines missing from the transcript", "0 of 2 (0%)"],
                                   ["Facts shown on screen that were captured", "1 of 2 (50%)"]]
