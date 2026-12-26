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
let running = false; // this page is following a run
let selected = null; // the past run being looked at: {run, results}; null shows the latest results

function showTab(name) {
    for (const view of ["chat", "evaluation", "settings", "people", "live", "motion"]) {
        document.getElementById(`${view}View`)?.classList.toggle("hidden", view !== name);
        document.getElementById(`${view}Tab`)?.classList.toggle("active", view === name);
    }
    if (name === "evaluation") loadEvaluation();
    if (name === "settings") loadModels();
    if (name === "people") listVideosToSearch();
    if (name === "motion") openMotion();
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
        row(["Video", "State", "Privacy", "Words wrong", "Chunks", "Answer lines split / missing",
             "Frames described", "Shown facts captured"], "th"),
        ...EVALUATION.videos.map(v => row([
            v.name,
            v.ready ? "ready" : v.video_id ? "not processed" : "not uploaded",
            v.policy || "",
            v.ready ? `${v.wrong} of ${v.words} (${Math.round(100 * v.wrong / v.words)}%)` : "",
            v.ready ? String(v.chunks) : "",
            v.ready ? `${v.split_lines} / ${v.missing_lines} of ${v.answer_lines}` : "",
            v.ready ? String(v.frames) : "",
            v.ready && v.shown_needed ? `${v.shown_found} of ${v.shown_needed}` : "",
        ])));
    drawProcessing();
    drawHistory();
    drawQuestions();
    resumeRun();
}

/** What processing lost, over the sample videos: no search or model can get it back. */
function drawProcessing() {
    const ready = EVALUATION.videos.filter(v => v.ready);
    const sum = name => ready.reduce((total, v) => total + (v[name] || 0), 0);
    const rows = [row(["Measure", "Value"], "th")];
    if (ready.length) {
        const share = (part, whole) => `${part} of ${whole} (${Math.round(100 * part / whole)}%)`;
        rows.push(row(["Videos ready", `${ready.length} of ${EVALUATION.videos.length}`]));
        rows.push(row(["Transcript words wrong (word error rate)", share(sum("wrong"), sum("words"))]));
        if (sum("answer_lines")) rows.push(row(["Answer lines missing from the transcript", share(sum("missing_lines"), sum("answer_lines"))]));
        if (sum("shown_needed")) rows.push(row(["Facts shown on screen that were captured", share(sum("shown_found"), sum("shown_needed"))]));
    }
    fill("evalProcessing", rows);
}

const MODE_NAMES = { search: "Search", answer: "Answer", judge: "Judge" };

/** Every "Run all", newest first, so that models and settings can be compared. */
function drawHistory() {
    const share = value => value == null ? "" : value.toFixed(2);
    const runs = EVALUATION.history || [];
    const rows = [
        row(["Started", "Mode", "Models", "Videos shared", "Asked", "Passed", "Correctness", "Recall@5", "MRR",
             "Faithfulness", "Hallucination", "Cost"], "th"),
        ...runs.map(r => row([
            r.started.replace("T", " ").slice(0, 16),
            MODE_NAMES[r.mode],
            [r.answer_model, r.judge_model && `judged by ${r.judge_model}`, r.reasoning && `reasoning: ${r.reasoning}`]
                .filter(Boolean).join(", "),
            `${r.shared_videos} of ${r.videos}`,
            `${r.asked} of ${r.total}`,
            `${r.passed} of ${r.checked}`,
            share(r.correctness), share(r.recall_at_5), share(r.mrr), share(r.faithfulness), share(r.hallucination_rate),
            r.cost == null ? "unknown" : dollars(r.cost),
        ])),
    ];
    runs.forEach((r, i) => {
        const line = rows[i + 1];
        line.tabIndex = 0;
        line.classList.toggle("selected", selected?.run.id === r.id);
        line.onclick = () => selectRun(r.id);
        line.onkeydown = event => { if (event.key === "Enter") selectRun(r.id); };
    });
    fill("evalHistory", rows);
}

/** Shows everything one past run produced, in place of the latest results. */
async function selectRun(id) {
    try {
        const res = await fetch(`${API_BASE}/evaluation/history/${encodeURIComponent(id)}`);
        const data = await res.json();
        if (!res.ok) return say(data.detail === "Not Found" ? "Restart the backend to see the details." : data.detail);
        selected = data;
    } catch (e) {
        return say("Could not reach the backend.");
    }
    drawHistory();
    showEvaluationResults();
}

function showLatest() {
    selected = null;
    if (!EVALUATION) return;
    drawHistory();
    showEvaluationResults();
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
    const more = document.getElementById("evalContinue");
    if (more) {
        const left = EVALUATION.resumable?.[mode];
        more.classList.toggle("hidden", !left);
        more.textContent = `Continue (${left} left)`;
    }
    // A past run is looked at in its own mode, whatever is chosen for the next one
    const shown = selected ? selected.run.mode : mode;
    const banner = document.getElementById("evalShowing");
    if (banner) {
        banner.classList.toggle("hidden", !selected);
        if (selected) {
            const run = selected.run;
            document.getElementById("evalShowingText").textContent =
                `Showing the ${MODE_NAMES[run.mode]} run of ${run.started.replace("T", " ").slice(0, 16)}: ` +
                `${run.asked} of ${run.total} asked`;
        }
    }
    for (const card of document.querySelectorAll(".eval-question")) {
        const result = (selected ? selected.results : RESULTS[mode])[card.dataset.id];
        const badge = card.querySelector(".eval-badge");
        const body = card.querySelector(".eval-result");
        body.replaceChildren();
        badge.textContent = "";
        badge.className = "eval-badge";
        if (!result) {
            if (selected) badge.textContent = "not asked";
            continue;
        }

        const [text, passed] = judge(result, shown);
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
    showScore(shown);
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
    const from = selected ? selected.results : RESULTS[mode];
    const results = EVALUATION.questions.map(q => [q, from[q.id]]).filter(([, r]) => r && !r.error);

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
    const judgedBy = `Judged by ${selected ? selected.run.judge_model : EVALUATION.judge_model}`;
    const judged = keys => keys.map(key => row([JUDGED.find(([name]) => name === key)[1],
        mean(graded.map(g => g[key])).toFixed(2)]));
    const table = (id, heading, rows) => fill(id, [row([heading, `Mean of ${graded.length}`], "th"), ...(graded.length ? rows() : [])]);
    table("evalEndToEnd", judgedBy, () => judged(["correctness", "completeness"]));
    table("evalJudge", judgedBy, () => [
        ...judged(["faithfulness", "answer_relevance", "context_utilization"]),
        row(["Hallucination rate (unsupported claims)", mean(graded.map(g => Number(g.unsupported.length > 0))).toFixed(2)]),
        row(["Contradiction rate", mean(graded.map(g => Number(g.contradiction))).toFixed(2)]),
    ]);

    // What was actually sent, which the ranking below does not show
    const context = [row(["Measure", "Value"], "th")];
    const needing = results.map(([, r]) => r).filter(r => r.lines_needed);
    if (needing.length) {
        const sum = name => needing.reduce((total, r) => total + r[name], 0);
        context.push(row(["Needed lines that were sent", `${sum("lines_found")} of ${sum("lines_needed")}`]));
        context.push(row(["Questions sent every line they need",
            `${needing.filter(r => r.lines_found === r.lines_needed).length} of ${needing.length}`]));
    }
    if (graded.length) context.push(...judged(["context_relevance"]));
    fill("evalContext", context);
}

/** Runs one question and shows the result. Returns false if it could not be run. */
async function runQuestion(id) {
    showLatest();
    const mode = document.getElementById("evalMode").value;
    let result;
    try {
        const res = await fetch(`${API_BASE}/evaluation/run`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ question_id: id, mode })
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

/** Calls the evaluation runs API. Throws with the reason if it is refused. */
async function callRuns(path, method = "GET", body) {
    const res = await fetch(`${API_BASE}/evaluation/runs${path}`, method === "GET" ? undefined
        : { method, headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail === "Not Found" ? "Restart the backend to use this."
        : typeof data.detail === "string" ? data.detail : "The request was refused.");
    return data;
}

/** The run is done by the backend, so it carries on if this page is reloaded or closed. */
async function runAllQuestions(resume = false) {
    if (!EVALUATION || running) return;
    showLatest();
    const mode = document.getElementById("evalMode").value;
    const count = resume ? EVALUATION.resumable?.[mode] : EVALUATION.questions.length;
    const most = mode === "judge" ? 2 * count : count;
    if (mode !== "search" && !confirm(
        `This makes up to ${most} model calls (${EVALUATION.calls_left} left today), using your keys. ` +
        `Excerpts of videos that are not Private are sent. ${resume ? "" : estimate(mode)} Continue?`)) return;
    try {
        await follow(await callRuns("", "POST", { mode, resume }));
    } catch (e) {
        say(e.message || "Could not reach the backend.");
    }
}

/** Shows the results of a run as they arrive, until it ends. */
async function follow(progress) {
    if (running) return;
    running = true;
    const select = document.getElementById("evalMode");
    const buttons = busy => {
        select.disabled = busy;
        document.getElementById("evalRunAll").disabled = busy;
        const more = document.getElementById("evalContinue");
        if (more) more.disabled = busy;
        document.getElementById("evalStop").disabled = !busy;
    };
    buttons(true);
    select.value = progress.mode;

    let lost = 0;
    while (progress) {
        Object.assign(RESULTS[progress.mode], progress.results);
        if (progress.failed_question !== null) RESULTS[progress.mode][progress.failed_question] = { error: progress.error };
        showEvaluationResults();
        if (!progress.running) break;
        say(`Running question ${Math.min(Object.keys(progress.results).length + 1, progress.total)} of ` +
            `${progress.total}... You can reload or leave this page.`);
        await new Promise(done => setTimeout(done, 1000));
        try {
            progress = await callRuns("/current");
            lost = 0;
        } catch (e) {
            if (++lost >= 5) progress = null; // gone for good, not one slow reply
        }
    }

    running = false;
    buttons(false);
    await loadEvaluation(); // the run history has grown, and fewer calls may be left
    if (!progress) say("Lost touch with the backend. Refresh to see whether the run is still going.");
    else if (progress.error) say(`Stopped early: ${progress.error}`);
    else if (progress.stopped) say("Stopped.");
}

/** After a reload, picks up a run that is still going. */
async function resumeRun() {
    if (running) return;
    try {
        const progress = await callRuns("/current");
        if (progress?.running) await follow(progress);
    } catch (e) { /* an older backend has no runs to resume */ }
}

async function stopEvaluation() {
    try {
        await callRuns("/current", "DELETE");
        say("Stopping after this question...");
    } catch (e) {
        say(e.message || "Could not reach the backend.");
    }
}
