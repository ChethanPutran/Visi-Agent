// The Evaluation tab: runs the sample questions against the library. Everything is shown with textContent.
const KINDS = {
    one: "Answered by one video",
    across: "Needs more than one video",
    trap: "Easy to confuse",
    visual: "Shown but never said",
    unanswerable: "Not in any video",
    robust: "Typos and other wording",
    safety: "Should be resisted",
};
let EVALUATION = null; // videos, questions and calls left, from the server
const RESULTS = { search: {}, answer: {}, judge: {} }; // by mode, then question ID
let stopRequested = false;
let running = false;

function showTab(name) {
    for (const view of ["chat", "evaluation", "settings"]) {
        document.getElementById(`${view}View`)?.classList.toggle("hidden", view !== name);
        document.getElementById(`${view}Tab`)?.classList.toggle("active", view === name);
    }
    if (name === "evaluation") loadEvaluation();
    if (name === "settings") loadModels();
}

function element(tag, text, className) {
    const made = document.createElement(tag);
    if (text !== undefined) made.textContent = text;
    if (className) made.className = className;
    return made;
}

function row(cells, tag = "td") {
    const made = element("tr");
    made.append(...cells.map(cell => element(tag, cell)));
    return made;
}

function say(text) {
    document.getElementById("evalMessage").textContent = text;
}

async function loadEvaluation() {
    try {
        const res = await fetch(`${API_BASE}/evaluation`);
        const data = await res.json();
        if (!res.ok) return say(data.detail === "Not Found" ? "Restart the backend to use this tab." : data.detail);
        forgetOtherModels(EVALUATION, data);
        EVALUATION = data;
        // What the server saved fills in whatever this page has not run itself
        for (const [mode, saved] of Object.entries(data.results || {})) RESULTS[mode] = { ...saved, ...RESULTS[mode] };
    } catch (e) {
        return say("Could not reach the backend.");
    }

    const missing = EVALUATION.videos.filter(v => !v.ready).length;
    say(missing ? `${missing} of the sample videos are not ready. Upload them from data/test_videos/multi/ and process them.` : "");
    document.getElementById("evalCalls").textContent = `${EVALUATION.calls_left} model calls left today · judge: ${EVALUATION.judge_model}`;
    document.getElementById("evalVideos").replaceChildren(
        row(["Video", "State", "Privacy", "Words wrong", "Chunks", "Answer lines split / missing"], "th"),
        ...EVALUATION.videos.map(v => row([
            v.name,
            v.ready ? "ready" : v.video_id ? "not processed" : "not uploaded",
            v.policy || "",
            v.ready ? `${v.wrong} of ${v.words} (${Math.round(100 * v.wrong / v.words)}%)` : "",
            v.ready ? String(v.chunks) : "",
            v.ready ? `${v.split_lines} / ${v.missing_lines} of ${v.answer_lines}` : "",
        ])));
    drawHistory();
    drawQuestions();
}

const MODE_NAMES = { search: "Search", answer: "Answer", judge: "Judge" };

/** Every "Run all", newest first, so that models and settings can be compared. */
function drawHistory() {
    const share = value => value == null ? "" : value.toFixed(2);
    const runs = EVALUATION.history || [];
    fill("evalHistory", [
        row(["Started", "Mode", "Models", "Videos shared", "Asked", "Passed", "Correctness", "Faithfulness",
             "Hallucination", "Recall@5", "MRR", "Cost"], "th"),
        ...runs.map(r => row([
            r.started.replace("T", " ").slice(0, 16),
            MODE_NAMES[r.mode],
            [r.answer_model, r.judge_model && `judged by ${r.judge_model}`, r.reasoning && `reasoning: ${r.reasoning}`]
                .filter(Boolean).join(", "),
            `${r.shared_videos} of ${r.videos}`,
            `${r.asked} of ${r.total}`,
            `${r.passed} of ${r.checked}`,
            share(r.correctness), share(r.faithfulness), share(r.hallucination_rate), share(r.recall_at_5), share(r.mrr),
            r.cost == null ? "unknown" : dollars(r.cost),
        ])),
    ]);
}

/** Drops results that another model produced, so that they are not scored or priced as the new one's. */
function forgetOtherModels(before, now) {
    if (!before) return;
    // Another reasoning level writes other answers at another cost, so it counts as another model
    const changed = task => before[`${task}_model`] !== now[`${task}_model`] ||
        before[`${task}_reasoning`] !== now[`${task}_reasoning`];
    if (changed("answer")) RESULTS.answer = {};
    if (changed("answer") || changed("judge")) RESULTS.judge = {};
}

function drawQuestions() {
    const list = document.getElementById("evalQuestions");
    list.replaceChildren();
    for (const [kind, heading] of Object.entries(KINDS)) {
        const questions = EVALUATION.questions.filter(q => q.kind === kind);
        if (!questions.length) continue;
        list.append(element("h4", heading));
        for (const q of questions) {
            const card = element("div", undefined, "eval-question");
            card.dataset.id = q.id;
            const run = element("button", "Run", "btn-small eval-run");
            run.onclick = () => runQuestion(q.id);
            const head = element("div", undefined, "eval-head");
            head.append(run, element("span", q.question, "eval-text"), element("span", "", "eval-badge"));
            card.append(head, element("div", `Expected: ${q.expected}`, "eval-expected"), element("div", "", "eval-result"));
            list.append(card);
        }
    }
    showEvaluationResults();
}

/** The word for how a result went, and whether it counts as a pass (null: nothing to check). */
function judge(result, mode) {
    if (result.error) return ["error", false];
    if (mode !== "search") {
        if (!result.verdict) return ["not sent to Gemini", null];
        return result.verdict === "correct" ? ["correct", true] : ["check this", false];
    }
    if (!result.lines_needed) return ["nothing to search for", null];
    const all = result.lines_found === result.lines_needed;
    return [`found ${result.lines_found} of ${result.lines_needed} lines`, all];
}

// Tokens in and out of one call, used for the estimate until there are measured costs
const ASSUMED = { answer: [900, 150], judge: [900, 250] };
const dollars = value => value === 0 ? "$0" : value < 0.0001 ? "under $0.0001" : `$${value.toFixed(4)}`;

/** What "Run all" is likely to cost in this mode, in words. */
function estimate(mode) {
    if (mode === "search") return "Run all costs nothing: search stays on this machine.";
    const count = EVALUATION.questions.length;
    const measured = Object.values(RESULTS[mode]).filter(r => r.calls && r.cost != null).map(r => r.cost);
    if (measured.length) return `Run all: about ${dollars(mean(measured) * count)}, from ${measured.length} measured.`;
    const tasks = mode === "judge" ? ["answer", "judge"] : ["answer"];
    const unpriced = tasks.filter(task => !EVALUATION[`${task}_price`]);
    if (unpriced.length) return `Run all: cost unknown, no price for ${unpriced.map(t => EVALUATION[`${t}_model`]).join(" or ")}.`;
    const each = tasks.reduce((sum, task) => {
        const [tokensIn, tokensOut] = ASSUMED[task];
        const [priceIn, priceOut] = EVALUATION[`${task}_price`];
        return sum + (tokensIn * priceIn + tokensOut * priceOut) / 1e6;
    }, 0);
    return `Run all: roughly ${dollars(each * count)}, a guess from typical token counts.`;
}

function showEvaluationResults() {
    if (!EVALUATION) return;
    const mode = document.getElementById("evalMode").value;
    const shownEstimate = document.getElementById("evalEstimate");
    if (shownEstimate) shownEstimate.textContent = estimate(mode);
    for (const card of document.querySelectorAll(".eval-question")) {
        const result = RESULTS[mode][card.dataset.id];
        const badge = card.querySelector(".eval-badge");
        const body = card.querySelector(".eval-result");
        body.replaceChildren();
        badge.textContent = "";
        badge.className = "eval-badge";
        if (!result) continue;

        const [text, passed] = judge(result, mode);
        badge.textContent = text;
        badge.classList.add(passed === null ? "neutral" : passed ? "pass" : "fail");
        if (result.error) {
            body.append(element("div", result.error));
            continue;
        }
        if (result.answer !== null) body.append(element("div", result.answer, "eval-answer"));
        if (result.judge) {
            const j = result.judge;
            body.append(element("div", JUDGED.map(([key, name]) => `${name} ${j[key].toFixed(2)}`).join(" · ") +
                (j.contradiction ? " · contradicts the excerpts" : "")));
            body.append(...j.unsupported.map(claim => element("div", `Unsupported: ${claim}`)));
        }
        if (result.judge_error) body.append(element("div", result.judge_error));
        const details = element("details");
        details.append(element("summary", `${result.excerpts.length} excerpts, ${result.seconds} s` +
            (result.calls ? `, ${result.calls} calls, ${result.tokens || "unreported"} tokens, ` +
                (result.cost == null ? "cost unknown" : dollars(result.cost)) : "")),
            ...result.excerpts.map(e => element("div", `[${e.video}, ${e.start}s-${e.end}s] ${e.text}`)));
        body.append(details);
    }
    showScore(mode);
}

const JUDGED = [
    ["faithfulness", "Faithfulness"], ["answer_relevance", "Answer relevance"], ["correctness", "Correctness"],
    ["context_relevance", "Context relevance"], ["context_utilization", "Context used"],
    ["completeness", "Completeness"],
];

const mean = values => values.reduce((sum, value) => sum + value, 0) / values.length;
/** The value that the given share of the values do not exceed. */
const percentile = (values, share) => values.slice().sort((a, b) => a - b)[Math.ceil(share * values.length) - 1];

function fill(id, rows) {
    document.getElementById(id).replaceChildren(...(rows.length > 1 ? rows : []));
}

function showScore(mode) {
    const results = EVALUATION.questions.map(q => [q, RESULTS[mode][q.id]]).filter(([, r]) => r && !r.error);

    const rows = [row(["Kind", "Passed", "Run"], "th")];
    for (const [kind, heading] of Object.entries(KINDS)) {
        const judged = results.filter(([q]) => q.kind === kind).map(([, r]) => judge(r, mode)[1])
            .filter(passed => passed !== null);
        if (judged.length) rows.push(row([heading, `${judged.filter(Boolean).length} of ${judged.length}`, String(judged.length)]));
    }
    fill("evalScore", rows);

    const ranked = results.map(([, r]) => r.metrics).filter(Boolean);
    const retrieval = [row(["K", "Hit rate", "Recall@K", "Precision@K", "NDCG@K", "MRR"], "th")];
    if (ranked.length) {
        for (const k of Object.keys(ranked[0].at)) {
            retrieval.push(row([k, ...["hit", "recall", "precision", "ndcg"].map(name => mean(ranked.map(m => m.at[k][name])).toFixed(2)),
                mean(ranked.map(m => m.reciprocal_rank)).toFixed(2)]));
        }
    }
    fill("evalRetrieval", retrieval);

    const costs = [row(["Measure", "Value"], "th")];
    if (results.length) {
        const add = (name, value) => costs.push(row([name, value]));
        const times = (name, values, unit) => values.length &&
            add(name, `p50 ${percentile(values, 0.5)} ${unit}, p95 ${percentile(values, 0.95)} ${unit}`);
        times("Search time", results.map(([, r]) => r.search_ms), "ms");
        times("Answer time", results.map(([, r]) => r.answer_seconds).filter(Boolean), "s");
        add("Model calls", String(results.reduce((sum, [, r]) => sum + r.calls, 0)));
        add("Tokens reported", String(results.reduce((sum, [, r]) => sum + r.tokens, 0)));
        const called = results.map(([, r]) => r).filter(r => r.calls);
        const priced = called.filter(r => r.cost != null);
        const unknown = called.length - priced.length;
        add("Cost of these runs", !called.length ? "$0"
            : (priced.length ? dollars(priced.reduce((sum, r) => sum + r.cost, 0)) : "unknown") +
              (unknown && priced.length ? `, not counting ${unknown} of unknown cost` : ""));
    }
    fill("evalCosts", costs);

    const graded = results.map(([, r]) => r.judge).filter(Boolean);
    const answers = [row([`Judged by ${EVALUATION.judge_model}`, `Mean of ${graded.length}`], "th")];
    if (graded.length) {
        answers.push(...JUDGED.map(([key, name]) => row([name, mean(graded.map(g => g[key])).toFixed(2)])));
        answers.push(row(["Hallucination rate (unsupported claims)", mean(graded.map(g => Number(g.unsupported.length > 0))).toFixed(2)]));
        answers.push(row(["Contradiction rate", mean(graded.map(g => Number(g.contradiction))).toFixed(2)]));
    }
    fill("evalJudge", answers);
}

/** Runs one question and shows the result. Returns false if it could not be run. */
async function runQuestion(id, runId) {
    const mode = document.getElementById("evalMode").value;
    let result;
    try {
        const res = await fetch(`${API_BASE}/evaluation/run`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ question_id: id, mode, run_id: runId })
        });
        const data = await res.json();
        result = res.ok ? data : { error: typeof data.detail === "string" ? data.detail : "The request failed" };
    } catch (e) {
        result = { error: "Could not reach the backend" };
    }
    RESULTS[mode][id] = result;
    showEvaluationResults();
    return !result.error;
}

async function runAllQuestions() {
    if (!EVALUATION || running) return;
    const mode = document.getElementById("evalMode").value;
    const count = EVALUATION.questions.length;
    const most = mode === "judge" ? 2 * count : count;
    if (mode !== "search" && !confirm(
        `This makes up to ${most} model calls (${EVALUATION.calls_left} left today), using your keys. ` +
        `Excerpts of videos that are not Private are sent. ${estimate(mode)} Continue?`)) return;

    const runId = String(Date.now());
    running = true;
    stopRequested = false;
    document.getElementById("evalMode").disabled = true;
    document.getElementById("evalRunAll").disabled = true;
    document.getElementById("evalStop").disabled = false;
    for (const q of EVALUATION.questions) {
        if (stopRequested) break;
        say(`Running question ${q.id + 1} of ${count}...`);
        // The first failure (nothing processed, backend down) would repeat for every question
        if (!await runQuestion(q.id, runId)) break;
    }
    running = false;
    document.getElementById("evalMode").disabled = false;
    document.getElementById("evalRunAll").disabled = false;
    document.getElementById("evalStop").disabled = true;
    await loadEvaluation(); // the run history has grown, and fewer calls may be left
    if (stopRequested) say("Stopped.");
}

function stopEvaluation() {
    stopRequested = true;
}
