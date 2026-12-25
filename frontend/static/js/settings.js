// The Settings tab: providers, and the model used for each task. Uses element() and row() from evaluation.js.
let MODELS = null;
const TASK_NAMES = { answer: "Answers and summaries", judge: "Judging", vision: "Reading frames" };

function sayInSettings(text) {
    document.getElementById("settingsMessage").textContent = text;
}

/** Calls the settings API. Returns the reply, or null after saying what went wrong. */
async function callSettings(path, method = "GET", body) {
    try {
        const res = await fetch(`${API_BASE}/settings/${path}`, body || method !== "GET"
            ? { method, headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body) }
            : undefined);
        const data = await res.json();
        if (res.ok) return data;
        sayInSettings(data.detail === "Not Found" ? "Restart the backend to use this tab."
            : typeof data.detail === "string" ? data.detail : "The request was refused.");
    } catch (e) {
        sayInSettings("Could not reach the backend.");
    }
    return null;
}

function showLimits(data) {
    document.getElementById("dailyCalls").value = data.daily_calls;
    document.getElementById("callsLeft").textContent = `${data.calls_left} left today`;
}

async function loadLimits() {
    if (!document.getElementById("dailyCalls")) return;
    const data = await callSettings("limits");
    if (data) showLimits(data);
}

async function saveLimits() {
    const value = document.getElementById("dailyCalls").value.trim();
    const daily_calls = Number(value);
    if (!value || !Number.isInteger(daily_calls) || daily_calls < 0) return sayInSettings("Enter a whole number, 0 or more.");
    const data = await callSettings("limits", "PUT", { daily_calls });
    if (data) {
        showLimits(data);
        sayInSettings("Limit saved. It applies at once.");
    }
}

async function loadModels() {
    sayInSettings("");
    loadLimits();
    const data = await callSettings("models");
    if (data) showModels(data);
}

const OTHER = "__other__"; // the choice that lets a name be typed
let OFFERED = {}; // the request for each provider's models, so that it is made once
let LISTED = {}; // by task, the models it was offered, with the reasoning levels of each
const LEVELS = ["none", "minimal", "low", "medium", "high"];
const LEVEL_NAMES = { "": "Model's default", none: "Off", minimal: "Minimal", low: "Low", medium: "Medium", high: "High" };

/** Fills the task's model list with the provider's models, keeping `selected` even if it is not among them. */
async function offerModels(task, selected) {
    const provider = document.getElementById(`${task}Provider`).value;
    const list = document.getElementById(`${task}Model`);
    const path = `providers/${encodeURIComponent(provider)}/models${task === "vision" ? "?vision=true" : ""}`;
    OFFERED[path] ||= callSettings(path);
    const first = task === "vision" ? new Option("Off: frames are not read", "") : new Option("Choose a model", "");
    list.replaceChildren(first, new Option(selected || "Loading...", selected));
    LISTED[task] = [];
    showReasoning(task);
    const offered = await OFFERED[path] || [];
    // The provider may have been changed while its list was loading
    if (document.getElementById(`${task}Provider`).value !== provider) return;

    const options = offered.map(m => new Option(m.label, m.name));
    if (selected && !offered.some(m => m.name === selected)) options.unshift(new Option(selected, selected));
    list.replaceChildren(first, ...options, new Option("Other: type a name", OTHER));
    list.value = selected;
    LISTED[task] = offered;
    showTyped(task);
    showReasoning(task);
}

/** Offers the reasoning levels the chosen model takes. The saved level shows only for the model it was saved for. */
function showReasoning(task) {
    const saved = MODELS.tasks[task];
    const model = chosenModel(task);
    const same = model === saved.model && document.getElementById(`${task}Provider`).value === saved.provider;
    const level = same ? saved.reasoning : "";
    const known = LISTED[task]?.find(m => m.name === model)?.levels;
    // A typed or unlisted model may take any level; the provider says if not
    const levels = known || (!model ? [] : same ? saved.levels : LEVELS);
    const offered = ["", ...levels, ...(level && !levels.includes(level) ? [level] : [])];
    const list = document.getElementById(`${task}Reasoning`);
    list.replaceChildren(...offered.map(value => new Option(LEVEL_NAMES[value], value)));
    list.value = level;
    list.disabled = offered.length === 1;
}

function showTyped(task) {
    const other = document.getElementById(`${task}Model`).value === OTHER;
    document.getElementById(`${task}Typed`).classList.toggle("hidden", !other);
}

function chosenModel(task) {
    const picked = document.getElementById(`${task}Model`).value;
    return picked === OTHER ? document.getElementById(`${task}Typed`).value.trim() : picked;
}

function showModels(data) {
    MODELS = data;
    OFFERED = {};
    LISTED = {};
    const rows = [row(["Task", "Provider", "Model", "Reasoning"], "th")];
    for (const [task, name] of Object.entries(TASK_NAMES)) {
        const provider = element("select");
        provider.id = `${task}Provider`;
        for (const p of data.providers) {
            const option = new Option(p.usable ? p.name : `${p.name} (no key)`, p.name);
            option.disabled = !p.usable;
            provider.append(option);
        }
        provider.value = data.tasks[task].provider || data.providers[0].name;
        provider.onchange = () => offerModels(task, ""); // a name from one provider means nothing to another

        const model = element("select");
        model.id = `${task}Model`;
        model.onchange = () => { showTyped(task); showReasoning(task); };
        const typed = element("input", undefined, "hidden");
        typed.id = `${task}Typed`;
        typed.placeholder = "model name";
        typed.onchange = () => showReasoning(task);
        const reasoning = element("select");
        reasoning.id = `${task}Reasoning`;

        const made = row([name]);
        const cells = [element("td"), element("td"), element("td")];
        cells[0].append(provider);
        cells[1].append(model, typed);
        cells[2].append(reasoning);
        made.append(...cells);
        rows.push(made);
    }
    document.getElementById("modelList").replaceChildren(...rows);
    for (const task of Object.keys(TASK_NAMES)) offerModels(task, data.tasks[task].model);

    document.getElementById("providerList").replaceChildren(
        row(["Provider", "Address", "Key in the env file", ""], "th"),
        ...data.providers.map(p => {
            // A server on this machine is usable without a key, so a tick would claim one that may not exist
            const local = /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])[:/]/.test(`${p.base_url}/`);
            const key = local ? "(optional on this machine)" : p.usable ? "✓" : "(not set)";
            const made = row([p.name, p.base_url || "Google's own", `${p.key_name} ${key}`]);
            const cell = element("td");
            if (!p.built_in) {
                const remove = element("button", "Remove", "btn-small");
                remove.onclick = () => removeProvider(p.name);
                cell.append(remove);
            }
            made.append(cell);
            return made;
        }));
}

async function saveModels() {
    const choices = {};
    for (const task of Object.keys(TASK_NAMES)) {
        const provider = document.getElementById(`${task}Provider`).value;
        const model = chosenModel(task);
        const reasoning = document.getElementById(`${task}Reasoning`).value;
        const before = MODELS.tasks[task];
        // Only what was changed, so that the rest keeps following the env file
        // With no model there is no provider to speak of
        if (model !== before.model || (model && (provider !== before.provider || reasoning !== before.reasoning)))
            choices[task] = { provider, model, reasoning };
    }
    if (!Object.keys(choices).length) return sayInSettings("Nothing was changed.");
    const data = await callSettings("models", "PUT", choices);
    if (data) {
        showModels(data);
        sayInSettings("Saved. It applies from the next question.");
    }
}

async function addProvider() {
    const name = document.getElementById("providerName").value.trim();
    const base_url = document.getElementById("providerUrl").value.trim();
    const data = await callSettings("providers", "POST", { name, base_url });
    if (data) {
        showModels(data);
        const added = data.providers.find(p => p.name === name);
        sayInSettings(added.usable ? "Added." : `Added. Put ${added.key_name} in the env file, then open this tab again.`);
    }
}

async function removeProvider(name) {
    const data = await callSettings(`providers/${encodeURIComponent(name)}`, "DELETE");
    if (data) {
        showModels(data);
        sayInSettings("Removed.");
    }
}
