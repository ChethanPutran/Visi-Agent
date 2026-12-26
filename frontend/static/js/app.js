const API_BASE = "http://localhost:8000/api/v1";
let VIDEO_ID = null;
let ALL_VIDEOS = [];
const CHECKED = new Set(); // videos ticked in the library

// --- Video Management ---
/**
 * Selects a video and updates the UI based on its current state.
 */
/**
 * Selects a video, updates the UI, and loads chat history.
 */
async function selectVideo(id) {
    if (id !== VIDEO_ID) {
        // Don't leave the previous video's results on screen
        for (const panel of ["transcript", "summary"]) {
            document.getElementById(`${panel}Section`).classList.add("hidden");
            document.getElementById(`${panel}Output`).textContent = "";
        }
    }
    if (id !== VIDEO_ID) leaveWatching();
    VIDEO_ID = id;
    localStorage.setItem("selectedVideo", id);
    document.getElementById("videoId").textContent = id;
    document.getElementById("videoInfo").classList.remove("hidden");
    
    showPolicy(id);

    // Update Chat Context Header
    const chatTitle = document.querySelector(".header-info h2");
    if (chatTitle) chatTitle.innerText = `Chatting: ${id.slice(0, 8)}...`;

    // 1. Fetch and Update Status/Buttons
    try {
        const res = await fetch(`${API_BASE}/videos/${id}/status`);
        const data = await res.json();
        if (id !== VIDEO_ID) return; // another video was chosen while waiting
        renderStatus(data);
        updateButtons(data.current_stage === "queued" ? "queued" : data.status);
    } catch (e) {
        console.log("No status yet.");
        if (id !== VIDEO_ID) return;
        updateButtons("uploaded"); 
    }

    // 2. Load Chat History for this specific video
    await loadChatHistory(id);
    
    renderLibrary(); // Refresh active class in library
}
/**
 * Fetches chat history from the backend and renders it.
 */
async function loadChatHistory(videoId) {
    const container = document.getElementById("chatContainer");
    
    // Clear existing messages and show a small loader or empty state
    container.innerHTML = '<div class="empty-state"><p><i class="fas fa-spinner fa-spin"></i> Loading history...</p></div>';

    try {
        const response = await fetch(`${API_BASE}/query/history${videoId ? `/${videoId}` : ""}`);
        const data = await response.json();
        if (videoId !== VIDEO_ID) return; // another chat is open now

        // Clear the "Loading" message
        container.innerHTML = "";

        if (data.history && data.history.length > 0) {
            let asked = "";
            data.history.forEach(msg => {
                // Determine if message is AI or User based on your backend schema
                // Assuming schema: { role: "user" | "assistant", content: "..." }
                const isAi = (msg.role === "assistant" || msg.role === "ai");
                if (!isAi) asked = msg.content;
                const recreated = msg.recreated !== undefined;
                const shown = appendMessage(msg.looked ? `From the frames: ${msg.content}` : msg.content, isAi);
                if (recreated) {
                    showRecreation(shown.querySelector(".message-content"), msg.sources[0].video_id, msg.recreated, msg.content);
                } else if (msg.sources) {
                    showEvidence(shown.querySelector(".message-content"), msg.sources, msg.looked ? "" : asked);
                }
            });
        } else {
            // If no history exists, show the default welcome
            container.innerHTML = `
                <div class="empty-state">
                    <div class="icon-circle"><i class="fas fa-robot"></i></div>
                    <p>${videoId ? "No previous chat found for this video. Ask a question to start!" : "Questions now search all videos."}</p>
                </div>`;
        }
    } catch (error) {
        console.error("Failed to fetch chat history:", error);
        if (videoId !== VIDEO_ID) return;
        container.innerHTML = '<div class="empty-state"><p>Could not load chat history.</p></div>';
    }
}

/**
 * Logic-driven button states:
 * - "Process": Enabled unless the video is being processed or waiting. It reads "Reprocess" once processed.
 * - "Transcript/Summary": Enabled ONLY if the video is finished.
 */
function updateButtons(status) {
    const processBtn = document.getElementById("processBtn");
    const transcriptBtn = document.getElementById("transcriptBtn");
    const summaryBtn = document.getElementById("summaryBtn");

    const isProcessing = (status === "processing" || status === "queued");
    const isDone = (status === "processed" || status === "failed");
    const hasFailed = (status === "failed");

    // Enable Process button ONLY if it's not currently working
    processBtn.disabled = isProcessing;
    processBtn.dataset.again = status === "processed" ? "yes" : "";

    // Enable analysis buttons only when finished
    transcriptBtn.disabled = !isDone;
    summaryBtn.disabled = !isDone;
    
    // Visual cue for the process button
    if (isProcessing) {
        processBtn.innerHTML = `<i class="fas fa-spinner fa-spin"></i> Processing...`;
    } else if (hasFailed) {
        processBtn.innerHTML = `↻ Retry Processing`;
    } else if (isDone) {
        processBtn.innerHTML = `↻ Reprocess`;
    } else {
        processBtn.innerHTML = `▶ Process Video`;
    }
}

/**
 * Starts the processing and toggles button states immediately
 */
async function processVideo() {
    if (!VIDEO_ID) return;
    if (document.getElementById("processBtn").dataset.again && !confirm(
        "Process this video again? It is transcribed again on this machine. Unless it is Private, this can use " +
        "model calls: for the summary, and for reading frames if it is Full.")) return;

    // UI Feedback: Disable immediately to prevent double-clicks
    updateButtons("processing");
    document.getElementById("statusSection").classList.remove("hidden");

    try {
        let response = await fetch(`${API_BASE}/videos/${VIDEO_ID}/process`, { method: "POST" });
        console.log("Process request sent, awaiting response...",response);
        response = await response.json();
        if (!response.success) throw new Error("Failed to start processing");
        
        watchStatus(VIDEO_ID);
    } catch (e) {
        alert("Failed to start processing.");
        updateButtons("failed");
    }
}
const WATCHED = new Set();

/** Polls one video until processing ends. */
function watchStatus(id) {
    if (WATCHED.has(id)) return;
    WATCHED.add(id);

    const poller = setInterval(async () => {
        const res = await fetch(`${API_BASE}/videos/${id}/status`);
        if (res.ok) {
            const data = await res.json();
            renderStatus(data);
            if (id === VIDEO_ID) updateButtons(data.current_stage === "queued" ? "queued" : data.status);
            if (!["processed", "failed"].includes(data.status)) return;
        }
        clearInterval(poller);
        WATCHED.delete(id);
        listVideos(); // the library shows each video's state
    }, 1000);
}

/** Rebuilds the status cards and selection after a page load. */
async function restoreState() {
    await listVideos();

    for (const video of ALL_VIDEOS) {
        const res = await fetch(`${API_BASE}/videos/${video.id}/status`);
        if (!res.ok) continue;
        const data = await res.json();
        if (data.current_stage === "not_started") continue;
        renderStatus(data);
        if (data.status === "processing" || data.current_stage === "queued") watchStatus(video.id);
    }

    const selected = localStorage.getItem("selectedVideo");
    if (ALL_VIDEOS.some(v => v.id === selected)) await selectVideo(selected);
    else if (ALL_VIDEOS.length) await loadChatHistory(null);
}

function renderStatus(data) {
    if (!data) return;

    // Status holds what is being processed or waiting, History what has finished
    const active = data.status === "processing" || data.current_stage === "queued";
    const finished = !active && ["processed", "failed"].includes(data.status);

    // 1. Try to find the existing card for this specific video
    let card = document.querySelector(`[data-video-id="${data.video_id}"]`);

    if (!active && !finished) { // not started yet, so there is nothing to show
        card?.remove();
        return showStatusCounts();
    }
    document.getElementById("statusSection").classList.remove("hidden");

    // 2. If it doesn't exist, create the initial shell
    if (!card) {
        card = document.createElement('div');
        card.setAttribute('data-video-id', data.video_id);
        card.className = `status-card-v2`;
        
        // Build the structure once
        card.innerHTML = `
            <div class="status-header">
                <span class="status-badge"></span>
                <span class="status-time"></span>
            </div>
            <div class="status-main">
                <div class="progress-circle-container">
                    <svg viewBox="0 0 36 36" class="circular-chart">
                        <path class="circle-bg" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
                        <path class="circle" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
                        <text x="18" y="20.35" class="percentage">0%</text>
                    </svg>
                </div>
                <div class="status-info">
                    <h4 class="stage-text"></h4>
                    <p class="message-text"></p>
                </div>
            </div>
            <div class="status-error hidden"></div>
            <ul class="event-log"></ul>
            <div class="status-footer">
                <div class="meta-item"><span>ID: ${data.video_id.slice(0, 8)}...</span></div>
                <div class="meta-item call-count"></div>
                <button class="btn-small">Details</button>
            </div>
        `;
        card.onclick = () => showDetails(data.video_id);
        card.title = "Show details";
    }

    // 3. Update only the parts that change (The "Patch")
    const percent = Math.round((data.progress || 0) * 100);
    const statusClass = (data.status || 'queued').toLowerCase();

    // Update classes and text without destroying elements
    card.className = `status-card-v2 ${statusClass}`;
    card.querySelector('.status-badge').innerText = data.status.replace('_', ' ');
    card.querySelector('.status-time').innerText = new Date(data.updated_at).toLocaleTimeString();
    card.querySelector('.stage-text').innerText = data.current_stage;
    card.querySelector('.message-text').innerText = data.message || 'Waiting to start...';
    
    // Update SVG Progress with CSS Transition support
    const circle = card.querySelector('.circle');
    circle.setAttribute('stroke-dasharray', `${percent}, 100`);
    card.querySelector('.percentage').textContent = `${percent}%`;

    card.querySelector('.call-count').textContent = data.calls
        ? `Model calls: ${data.calls.filter(c => !c.error?.startsWith("Not sent")).length}` : "Model calls: not recorded";

    // Processing history
    card.querySelector('.event-log').replaceChildren(...(data.stages || []).map(event => {
        const item = document.createElement('li');
        item.textContent = `${new Date(event.start_time).toLocaleTimeString()}  ${event.message || event.stage}`;
        return item;
    }));

    // Handle Error visibility
    const errorDiv = card.querySelector('.status-error');
    if (data.error) {
        errorDiv.innerHTML = `<i class="fas fa-exclamation-triangle"></i> `;
        errorDiv.append(data.error); // as text: it can contain a file name
        errorDiv.classList.remove('hidden');
    } else {
        errorDiv.classList.add('hidden');
    }

    const list = document.getElementById(finished ? "historyList" : "statusList");
    // The one being processed comes before those waiting; otherwise the latest is first
    card.dataset.order = `${data.status === "processing" ? 1 : 0} ${data.updated_at}`;
    placeCard(card, list || document.getElementById("statusList"));
    showStatusCounts();
    if (data.video_id === DETAILS_ID && active) showDetails(data.video_id); // keep an open window current
}

// --- Details of one processing run ---
let DETAILS_ID = null;

function closeDetails() {
    DETAILS_ID = null;
    document.getElementById("details").classList.add("hidden");
}

const made = (tag, text) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
};

/** A heading and a table, or a line saying there is nothing. Everything is set as text. */
function section(title, headings, rows, none) {
    if (!rows.length) return [made("h4", title), made("p", none)];
    const table = made("table");
    table.className = "eval-table";
    for (const [cells, tag] of [...(headings ? [[headings, "th"]] : []), ...rows.map(r => [r, "td"])]) {
        const line = made("tr");
        line.append(...cells.map(cell => made(tag, String(cell ?? ""))));
        table.append(line);
    }
    return [made("h4", title), table];
}

async function showDetails(id) {
    DETAILS_ID = id;
    const panel = document.getElementById("details");
    const body = document.getElementById("detailsBody");
    const opening = panel.classList.contains("hidden");
    panel.classList.remove("hidden");
    if (opening) body.replaceChildren(made("p", "Loading..."));

    let data;
    try {
        const res = await fetch(`${API_BASE}/videos/${id}/details`);
        data = await res.json();
        if (!res.ok) throw new Error(data.detail === "Not Found" ? "Restart the backend to see details." : data.detail);
    } catch (e) {
        return body.replaceChildren(made("p", e.message || "Could not load the details."));
    }
    if (DETAILS_ID !== id) return; // closed, or another was opened, while this loaded

    const time = value => value ? new Date(value).toLocaleTimeString() : "";
    const seconds = value => value == null ? "" : `${value.toFixed(1)} s`;
    const status = data.status || { stages: [], calls: null };
    const stages = status.stages || [];
    const took = (stage, i) => stages[i + 1]
        ? seconds((new Date(stages[i + 1].start_time) - new Date(stage.start_time)) / 1000) : "";
    const calls = status.calls || [];
    const sent = calls.filter(c => !c.error?.startsWith("Not sent"));
    const total = key => sent.reduce((sum, c) => sum + c[key], 0);

    document.getElementById("detailsTitle").textContent = data.name;
    body.replaceChildren(
        ...section("Video", null, [
            ["ID", data.video_id], ["Privacy", data.policy], ["Uploaded", new Date(data.uploaded_at).toLocaleString()],
            ["Size", `${(data.file_size / 1048576).toFixed(2)} MB`], ["Length", seconds(data.duration)],
            ["Picture", data.width ? `${data.width} x ${data.height}, ${Math.round(data.fps || 0)} fps` : ""],
        ], ""),
        ...section("Latest processing run", null, data.status ? [
            ["Status", status.status], ["Stage", status.current_stage], ["Message", status.message],
            ["Error", status.error || "none"], ["Started", time(stages[0]?.start_time)],
            ["Last update", time(status.updated_at)],
            ["Total time", stages.length ? seconds((new Date(status.updated_at) - new Date(stages[0].start_time)) / 1000) : ""],
        ] : [], "This video has not been processed."),
        ...section("Steps", ["Time", "Stage", "Took", "Progress", "Message", "Error"], stages.map((s, i) =>
            [time(s.start_time), s.stage, took(s, i), `${Math.round((s.progress || 0) * 100)}%`, s.message, s.error]),
            "No steps recorded."),
        ...section(status.calls ? `Model calls: ${sent.length} sent, ${total("input_tokens")} tokens in, ` +
            `${total("output_tokens")} out` : "Model calls",
            ["Time", "Sent", "Model", "Tokens in", "Tokens out", "Took", "Result"], calls.map(c =>
                [time(c.at), c.what, c.model, c.input_tokens, c.output_tokens, seconds(c.seconds), c.error || "ok"]),
            status.calls ? "No model was called." : "Not recorded: this run was made before calls were counted."),
        ...section(`Search chunks`, ["Track", "Chunks"], Object.entries(data.chunks), "None."),
        ...section(`Summary`, null, data.summary ? [[data.summary]] : [], "No summary is saved."),
        ...section(`Frames described: ${data.scenes.length}`, ["From", "To", "What is shown"],
            data.scenes.map(s => [seconds(s.start), seconds(s.end), s.description]), "None."),
        ...(data.changes ? section(`Changes since version ${data.changes.since_version}: ${data.changes.changes.length}`,
            ["From", "To", "What", "Before", "After"], data.changes.changes.map(c =>
                [seconds(c.start), seconds(c.end), `${c.track} ${c.type}`, c.before, c.after]),
            "Nothing said or shown differs.") : []),
        ...section(`Sounds heard: ${(data.sounds || []).length}`, ["From", "To", "Sounds"],
            (data.sounds || []).map(s => [seconds(s.start), seconds(s.end), s.sounds.join(", ")]),
            "Only speech, or nothing the model could name."),
        ...section(`Transcript: ${data.transcript.length} segments`, ["From", "To", "Said"],
            data.transcript.map(s => [seconds(s.start), seconds(s.end), s.text]), "None."),
    );
}

/** Puts the card in its place, moving it only if it is not already there, so that it does not flicker. */
function placeCard(card, list) {
    const next = [...list.children].find(other => other !== card && other.dataset.order < card.dataset.order) || null;
    if (card.parentElement !== list || card.nextElementSibling !== next) list.insertBefore(card, next);
}

function showStatusTab(name) {
    for (const [tab, list] of [["status", "statusList"], ["history", "historyList"]]) {
        document.getElementById(`${tab}Tab`).classList.toggle("active", tab === name);
        document.getElementById(list).classList.toggle("hidden", tab !== name);
    }
    showStatusCounts();
}

function showStatusCounts() {
    const history = document.getElementById("historyList");
    if (!history) return;
    const running = document.getElementById("statusList").children.length;
    document.getElementById("statusTab").textContent = `Status (${running})`;
    document.getElementById("historyTab").textContent = `History (${history.children.length})`;
    const empty = document.getElementById("statusEmpty");
    const onStatus = history.classList.contains("hidden");
    empty.textContent = onStatus ? "Nothing is processing." : "Nothing has been processed yet.";
    empty.classList.toggle("hidden", Boolean(onStatus ? running : history.children.length));
}

async function listVideos() {
    try {
        const videos = [];
        for (let page = 1, more = true; more; page++) {
            const res = await fetch(`${API_BASE}/videos/list?limit=100&page=${page}`);
            const data = await res.json();
            videos.push(...(data.videos || []));
            more = Boolean(data.has_more);
        }
        ALL_VIDEOS = videos;
        renderLibrary();
    } catch (e) { console.error("Failed to list videos", e); }
}
/**
 * RESTORED: Deletes a video and its metadata from the server.
 * @param {string} id - The ID of the video to delete.
 * @param {Event} event - The click event (to stop propagation).
 */
async function deleteVideo(id, event) {
    if (event) event.stopPropagation();

    if (!confirm(`Are you sure you want to delete video ${id.slice(0,8)}...?`)) {
        return;
    }

    try {
        const res = await fetch(`${API_BASE}/videos/${id}`, {
            method: "DELETE"
        });

        if (res.ok) {
            console.log(`Video ${id} deleted.`);
            
            // --- UI RESET LOGIC ---
            if (VIDEO_ID === id) {
                VIDEO_ID = null;
                
                // Hide the Action/Info cards
                document.getElementById("videoInfo").classList.add("hidden");
                
                // 1. Hide the Result Sections
                document.getElementById("transcriptSection").classList.add("hidden");
                document.getElementById("summarySection").classList.add("hidden");

                // 2. Clear the actual text content
                document.getElementById("transcriptOutput").textContent = "";
                document.getElementById("summaryOutput").textContent = "";
                
                // Reset Chat Title
                const chatTitle = document.querySelector(".header-info h2");
                if (chatTitle) chatTitle.innerText = "Visi-Agent Chat";

                // Optional: Clear chat messages or show empty state
                const container = document.getElementById("chatContainer");
                container.innerHTML = `
                    <div class="empty-state">
                        <div class="icon-circle"><i class="fas fa-robot"></i></div>
                        <p>Video deleted. Select another video to begin.</p>
                    </div>`;
            }

            document.querySelector(`[data-video-id="${id}"]`)?.remove();
            showStatusCounts();
            await listVideos();
        } else {
            const error = await res.json();
            alert(`Could not delete the video: ${error.detail}`);
        }
    } catch (e) {
        console.error("Error deleting video:", e);
    }
}

/**
 * UPDATED: Renders the library with the delete button included.
 */
function renderLibrary() {
    const container = document.getElementById("videoListContainer");
    container.innerHTML = ALL_VIDEOS.length ? "" : '<p class="empty-msg">No videos found.</p>';
    
    ALL_VIDEOS.forEach(v => {
        const div = document.createElement("div");
        // Standardize status for CSS class naming
        const statusClass = (v.status || "unknown").toLowerCase();
        
        div.className = `video-item ${v.id === VIDEO_ID ? 'active' : ''}`;
        
        // The whole row selects the video, or unselects it if already selected; the delete button stops propagation
        div.onclick = () => v.id === VIDEO_ID ? resetChat() : selectVideo(v.id);
        div.style.cursor = "pointer";
        div.innerHTML = `
            <div class="video-item-content">
                <input type="checkbox" class="video-check" title="Select for processing">
                <span class="list-thumb-placeholder"><i class="fas fa-video"></i></span>
                <div class="video-text">
                    <span class="video-name"></span>
                    <small class="status-tag"></small>
                </div>
            </div>
            <button class="btn-replace" title="Replace with an edited version">
                <i class="fas fa-rotate"></i>
            </button>
            <button class="btn-delete" title="Delete Video">
                <i class="fas fa-trash"></i>
            </button>
        `;
        // Uploaders choose the file name, so set it as text, never as HTML
        div.querySelector(".video-name").textContent = v.filename || v.id.slice(0, 8);
        const tag = div.querySelector(".status-tag");
        tag.textContent = v.status;
        tag.classList.add(statusClass);
        if (v.thumbnail_path) {
            const image = document.createElement("img");
            image.className = "list-thumb";
            image.alt = "";
            // The icon stays until the picture has loaded, so a missing file leaves the icon
            image.onload = () => div.querySelector(".list-thumb-placeholder")?.replaceWith(image);
            image.src = `${API_BASE.replace("/api/v1", "")}/static/thumbnails/${encodeURIComponent(v.id)}.jpg`;
        }
        div.querySelector(".btn-delete").onclick = event => deleteVideo(v.id, event);
        div.querySelector(".btn-replace").onclick = event => {
            event.stopPropagation(); // must not select the video
            const picker = document.createElement("input");
            picker.type = "file";
            picker.accept = "video/*";
            picker.onchange = () => replaceVideo(v, picker.files[0]);
            picker.click();
        };
        const check = div.querySelector(".video-check");
        check.checked = CHECKED.has(v.id);
        check.onclick = event => event.stopPropagation(); // ticking must not select the video
        check.onchange = () => {
            check.checked ? CHECKED.add(v.id) : CHECKED.delete(v.id);
            showCheckedCount();
        };
        container.appendChild(div);
    });
    // Forget ticks of videos that have been deleted
    for (const id of CHECKED) if (!ALL_VIDEOS.some(v => v.id === id)) CHECKED.delete(id);
    showCheckedCount();
}

async function replaceVideo(video, file) {
    if (!file || !confirm(`Replace ${video.filename} with ${file.name}? Its chat is cleared. The old version is kept.`)) {
        return;
    }
    const form = new FormData();
    form.append("file", file);
    try {
        const res = await fetch(`${API_BASE}/videos/${video.id}/replace`, { method: "POST", body: form });
        if (!res.ok) {
            alert(`Could not replace the video: ${(await res.json()).detail}`);
            return;
        }
        if (VIDEO_ID === video.id) resetChat(); // what is on screen is about the old version
        await listVideos();
        showStatusCounts();
        watchStatus(video.id); // the server processes the new file straight away
    } catch (e) { alert("Error connecting to Visi-Agent."); }
}

function showCheckedCount() {
    const button = document.getElementById("processSelectedBtn");
    if (!button) return;
    button.disabled = !CHECKED.size;
    button.textContent = CHECKED.size ? `▶ Process selected (${CHECKED.size})` : "▶ Process selected";
}

/** Queues every ticked video that is not already processed or waiting. The server processes one at a time. */
async function processSelected() {
    const ids = Array.from(CHECKED);
    CHECKED.clear();
    renderLibrary();

    let skipped = 0;
    const failed = [];
    for (const id of ids) {
        try {
            const current = await fetch(`${API_BASE}/videos/${id}/status`);
            if (current.ok) {
                const data = await current.json();
                if (["processed", "processing"].includes(data.status) || data.current_stage === "queued") {
                    skipped++;
                    continue;
                }
            }
            const res = await fetch(`${API_BASE}/videos/${id}/process`, { method: "POST" });
            if (!res.ok) throw new Error();
            if (id === VIDEO_ID) updateButtons("processing");
            watchStatus(id);
        } catch (e) {
            failed.push(ALL_VIDEOS.find(v => v.id === id)?.filename || id.slice(0, 8));
        }
    }

    const notes = [];
    if (skipped) notes.push(`Skipped ${skipped} already processed or queued.`);
    if (failed.length) notes.push(`Could not start: ${failed.join(", ")}`);
    if (notes.length) alert(notes.join("\n"));
}
async function showPolicy(id) {
    const select = document.getElementById("videoPolicy");
    try {
        const res = await fetch(`${API_BASE}/videos/${id}/metadata`);
        const data = await res.json();
        // Another video may have been selected while this one was loading
        if (res.ok && id === VIDEO_ID) select.value = data.policy;
    } catch (e) { console.error("Failed to read the privacy setting", e); }
}

async function changePolicy() {
    const id = VIDEO_ID;
    try {
        const res = await fetch(`${API_BASE}/videos/${id}/policy`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ policy: document.getElementById("videoPolicy").value })
        });
        if (!res.ok) throw new Error();
    } catch (e) {
        alert("Could not change the privacy setting");
        showPolicy(id);
    }
}

async function uploadVideo() {
    const files = Array.from(document.getElementById("videoFile").files);
    if (!files.length) return alert("Select a video");

    const policy = document.getElementById("uploadPolicy")?.value || "private";
    let uploaded = null;
    // One at a time, so that a copy of an earlier file in the same selection is recognised
    for (const file of files) {
        uploaded = await uploadFile(file, policy, files.length > 1) || uploaded;
        listVideos();
    }
    if (uploaded) selectVideo(uploaded);
}

/** Uploads one file. Returns the ID of the video to use, or null if it failed. */
async function uploadFile(file, policy, several) {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("policy", policy);
    const named = several ? `${file.name}: ` : ""; // says which file a message is about

    try {
        const res = await fetch(`${API_BASE}/videos/upload`, { method: "POST", body: formData });
        const data = await res.json();
        if (!res.ok) {
            alert(`${named}Upload failed: ${data.detail}`);
            return null;
        }

        if (data.duplicate) {
            alert(named + data.message);
        } else if (data.similar_video_id && confirm(
            `${named}This looks like a copy of "${data.similar_filename}".\n\n` +
            "OK: use that video and remove this upload.\nCancel: keep both.")) {
            await fetch(`${API_BASE}/videos/${data.video_id}`, { method: "DELETE" });
            return data.similar_video_id;
        }
        return data.video_id;
    } catch (e) {
        alert(`${named}Upload failed`);
        return null;
    }
}

// --- Chat Management ---

async function handleSendMessage() {
    const chatInput = document.getElementById("chatInput");
    const question = chatInput.value.trim();
    if (!question) return;
    if (!VIDEO_ID && !ALL_VIDEOS.length) return alert("Upload and process a video first");
    if (MOMENT) return askAboutMoment(question, MOMENT);

    appendMessage(question, false);
    chatInput.value = "";
    
    const aiMsgObj = appendMessage("Thinking...", true);
    const contentDiv = aiMsgObj.querySelector('.message-content');

    try {
        const payload = VIDEO_ID 
            ? { video_id: VIDEO_ID, question, include_timestamps: true }
            : { question, video_ids: ALL_VIDEOS.map(v => v.id) };
        if (document.getElementById("citeSources")?.checked) payload.cite_sources = true;
        const endpoint = VIDEO_ID ? `${API_BASE}/query/ask` : `${API_BASE}/query/multi-video`;

        const res = await fetch(endpoint, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        
        const data = await res.json();
        const problem = typeof data.detail === "string" ? data.detail : "No response received.";
        contentDiv.innerText = data.answer || problem;
        showEvidence(contentDiv, data.sources || [], question);
    } catch (e) { contentDiv.innerText = "Error connecting to Visi-Agent."; }
}

/** Markdown from a model as HTML that can only show text: nothing in it can fetch an address. A model can be
 * led by text in a video to name one that would receive what is in it. */
function safeHtml(markdown) {
    return DOMPurify.sanitize(marked.parse(markdown), {
        ALLOWED_TAGS: ["p", "br", "hr", "strong", "em", "b", "i", "del", "sup", "sub", "code", "pre", "blockquote",
                       "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "thead", "tbody", "tr", "th",
                       "td", "span"],
        ALLOWED_ATTR: ["class", "colspan", "rowspan", "align"],
        ALLOW_DATA_ATTR: false,
        FORBID_TAGS: ["img"],
    });
}

function appendMessage(text, isAi) {
    const container = document.getElementById("chatContainer");
    const empty = container.querySelector(".empty-state");
    if (empty) empty.remove();

    const wrapper = document.createElement("div");
    wrapper.className = `message-wrapper ${isAi ? 'ai' : 'user'}`;
    wrapper.innerHTML = `
    <div class="avatar">${isAi ? 'VA' : 'U'}</div>
    <div class="message-content"></div>
    `;
    const content = wrapper.querySelector(".message-content");
    if (isAi) {
        content.innerHTML = safeHtml(text);
    } else {
        content.textContent = text;
    }
    container.appendChild(wrapper);
    container.scrollTop = container.scrollHeight;
    return wrapper;
}

// The parts of the videos the answer was given, each with the picture from the middle of it.
// Clicking one plays the video from where it starts
function showEvidence(content, sources, question) {
    if (!sources.length) return;
    const clock = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
    const list = document.createElement("div");
    list.className = "evidence";
    const label = document.createElement("p");
    label.textContent = "Parts the answer was given";
    list.appendChild(label);
    for (const { video_id, start, end } of sources.slice(0, 6)) {
        const picture = `${API_BASE}/videos/${encodeURIComponent(video_id)}/frame?at=${(start + end) / 2}`;
        const link = document.createElement("a");
        link.href = `${API_BASE}/videos/${encodeURIComponent(video_id)}/file#t=${start}`;
        link.onclick = event => {
            event.preventDefault();
            playFrom(list, link.href, start);
        };
        const image = document.createElement("img");
        image.src = picture;
        image.alt = "";
        image.loading = "lazy";
        image.onerror = () => image.remove(); // a video with sound only has no picture
        const name = VIDEO_ID ? "" : ALL_VIDEOS.find(v => v.id === video_id)?.filename;
        const caption = document.createElement("span");
        caption.textContent = `${name ? `${name} ` : ""}${clock(start)}${end > start ? `–${clock(end)}` : ""}`;
        link.append(image, caption);
        const part = document.createElement("div");
        part.append(link);
        addRecreate(part, list, { video_id, start, end });
        list.appendChild(part);
    }
    content.appendChild(list);
    if (question) addSecondLook(list, sources, question);
}

// Rebuild a table, diagram, code or equation shown in one part. One model call, then saved by the API
function addRecreate(part, list, source) {
    const chat = VIDEO_ID;
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Recreate";
    button.title = "Rebuilds a table, diagram, code or equation from one frame: one model call, for videos set to Full";
    button.onclick = async () => {
        button.disabled = true;
        const problem = list.querySelector(".recreate-problem") || list.appendChild(document.createElement("p"));
        problem.className = "recreate-problem";
        problem.textContent = "Recreating...";
        try {
            const res = await fetch(`${API_BASE}/query/recreate`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ source, video_id: chat })
            });
            const data = await res.json();
            if (!data.content) {
                problem.textContent = typeof data.detail === "string" ? data.detail : "No response received.";
                button.disabled = false;
                return;
            }
            problem.textContent = "";
            if (VIDEO_ID !== chat) return; // another chat is open now; this one has it saved
            const reply = appendMessage(data.content, true);
            showRecreation(reply.querySelector(".message-content"), source.video_id, data.at, data.content);
        } catch (e) {
            problem.textContent = "Error connecting to Visi-Agent.";
            button.disabled = false;
        }
    };
    part.appendChild(button);
}

// The rebuilt version with its diagrams drawn, a button to copy it, and the frame to check it against
function showRecreation(content, videoId, at, markdown) {
    drawDiagrams(content);
    const copy = document.createElement("button");
    copy.type = "button";
    copy.textContent = "Copy";
    copy.onclick = () => navigator.clipboard.writeText(markdown).then(() => copy.textContent = "Copied");
    const address = `${API_BASE}/videos/${encodeURIComponent(videoId)}/frame?at=${at}&width=1920`;
    const original = document.createElement("a");
    original.href = address;
    original.target = "_blank";
    original.className = "original-frame";
    const image = document.createElement("img");
    image.src = address;
    image.alt = "The frame it was rebuilt from";
    original.appendChild(image);
    content.append(copy, original);
}

// A diagram that names an address or changes mermaid's settings stays as text: its words come from the video
async function drawDiagrams(content) {
    if (!window.mermaid) return;
    for (const code of content.querySelectorAll("code.language-mermaid")) {
        const source = code.textContent;
        if (/img|https?:|url\(|@import|%%\{/i.test(source)) continue;
        try {
            const { svg } = await mermaid.render(`diagram${Math.random().toString(36).slice(2)}`, source);
            const figure = document.createElement("div");
            figure.className = "diagram";
            figure.innerHTML = svg; // mermaid sanitises it at the strict level
            code.parentElement.replaceWith(figure);
        } catch (e) {
            console.warn("Could not draw a diagram", e); // the text stays
        }
    }
}

// One player for each answer, moved to the part that was clicked
function playFrom(list, address, start) {
    let player = list.querySelector("video");
    if (!player) {
        player = document.createElement("video");
        player.controls = true;
        const problem = document.createElement("p");
        player.onerror = () => problem.textContent = "This browser cannot play this video.";
        list.append(player, problem);
    }
    player.src = address; // the #t in the address starts it at that time
    player.currentTime = start; // the same address again would not move it
    player.play().catch(() => {}); // the controls are there if the browser does not start it
}

// Send the frames of these parts to a model with the question. It costs a model call, so only when asked
function addSecondLook(list, sources, question) {
    const chat = VIDEO_ID;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "look";
    button.textContent = "Look at the frames";
    button.title = "Sends frames of these parts to the model: one model call, for videos set to Full";
    const problem = document.createElement("p");
    button.onclick = async () => {
        button.disabled = true;
        problem.textContent = "Looking...";
        try {
            const res = await fetch(`${API_BASE}/query/look`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ question, sources: sources.slice(0, 6), video_id: chat })
            });
            const data = await res.json();
            if (!data.answer) {
                problem.textContent = typeof data.detail === "string" ? data.detail : "No response received.";
                button.disabled = false;
                return;
            }
            problem.textContent = "";
            if (VIDEO_ID !== chat) return; // another chat is open now; this one has it saved
            const reply = appendMessage(`From the frames: ${data.answer}`, true);
            showEvidence(reply.querySelector(".message-content"), data.sources);
        } catch (e) {
            problem.textContent = "Error connecting to Visi-Agent.";
            button.disabled = false;
        }
    };
    list.append(button, problem);
}

function resetChat() {
    leaveWatching();
    VIDEO_ID = null;
    localStorage.removeItem("selectedVideo"); // so that a reload stays on all videos
    document.getElementById("videoInfo").classList.add("hidden");
    // Don't leave the video's results on screen
    for (const panel of ["transcript", "summary"]) {
        document.getElementById(`${panel}Section`)?.classList.add("hidden");
    }
    const chatTitle = document.querySelector(".header-info h2");
    if (chatTitle) chatTitle.innerText = "All videos";
    loadChatHistory(null);
    renderLibrary();
}

// --- Results Fetchers ---

async function fetchTranscript() {
    const id = VIDEO_ID;
    const res = await fetch(`${API_BASE}/videos/${id}/transcript`);
    const data = await res.json();
    if (id !== VIDEO_ID) return;
    document.getElementById("transcriptSection").classList.remove("hidden");
    document.getElementById("transcriptOutput").textContent =
        res.ok ? data : data.detail || "Could not load the transcript";
}

async function fetchSummary() {
    const id = VIDEO_ID;
    const res = await fetch(`${API_BASE}/videos/${id}/summary`);
    const data = await res.json();
    if (id !== VIDEO_ID) return;
    document.getElementById("summarySection").classList.remove("hidden");
    const output = document.getElementById("summaryOutput");
    if (res.ok) {
        output.innerHTML = safeHtml(data.summary);
    } else {
        output.textContent = data.detail || "Could not load the summary";
    }
}

// Initialize
/** Waits until the backend answers, which it does only once it has finished starting. */
async function waitForBackend() {
    for (let attempt = 1; ; attempt++) {
        try {
            const res = await fetch(`${API_BASE}/health/health`, { signal: AbortSignal.timeout(3000) });
            if (res.ok) break;
        } catch (e) { /* not listening yet */ }
        if (attempt === 15) document.getElementById("connectingHint").classList.remove("hidden");
        await new Promise(done => setTimeout(done, 1000));
    }
    document.getElementById("connecting").classList.add("hidden");
}

async function start() {
    await waitForBackend();
    await restoreState();
}

window.onload = start;
// --- Watching, and questions by voice ---

let WATCHING = null; // the video last played
let MOMENT = null;   // {video_id, at}: what was on screen when a question was spoken

document.addEventListener("play", event => {
    if (event.target.tagName === "VIDEO") WATCHING = event.target;
}, true);

function toggleWatch() {
    const player = document.getElementById("watchPlayer");
    if (!player.classList.contains("hidden")) return leaveWatching();
    player.src = `${API_BASE}/videos/${encodeURIComponent(VIDEO_ID)}/file`;
    player.classList.remove("hidden");
    for (const id of ["findItemBtn", "seenBtn", "objectBtn"]) document.getElementById(id)?.classList.remove("hidden");
    WATCHING = player;
    player.play().catch(() => {}); // the controls are there if the browser does not start it
}

// Closes the player, and forgets the moment: both belong to the chat that is being left
function leaveWatching() {
    const player = document.getElementById("watchPlayer");
    if (player) {
        player.pause();
        player.removeAttribute("src");
        player.classList.add("hidden");
    }
    for (const id of ["findItemBtn", "seenBtn", "objectBtn"]) document.getElementById(id)?.classList.add("hidden");
    WATCHING = null;
    setMoment(null);
}

/** The picture on screen now, or null if no video is being shown. */
function onScreen() {
    if (!WATCHING?.isConnected || !WATCHING.offsetParent) return null;
    const found = WATCHING.src.match(/\/videos\/([^/]+)\/file/);
    return found ? { video_id: decodeURIComponent(found[1]), at: Math.round(WATCHING.currentTime * 10) / 10 } : null;
}

function setMoment(moment) {
    MOMENT = moment;
    const chip = document.getElementById("momentChip");
    if (!chip) return;
    chip.classList.toggle("hidden", !moment);
    if (moment) {
        const at = `${Math.floor(moment.at / 60)}:${String(Math.floor(moment.at % 60)).padStart(2, "0")}`;
        chip.querySelector("span").textContent = `About the picture at ${at}`;
    }
}

/** The box dragged from one point to another, in fractions of the picture. */
function boxBetween(from, to, area) {
    const within = (value, size) => Math.min(Math.max(value / size, 0), 1);
    const [x1, x2] = [from.x, to.x].map(x => within(x - area.left, area.width)).sort((a, b) => a - b);
    const [y1, y2] = [from.y, to.y].map(y => within(y - area.top, area.height)).sort((a, b) => a - b);
    return { x: x1, y: y1, width: x2 - x1, height: y2 - y1 };
}

/** The picture at a moment, to drag a box on. `changed` is given the box, or null while it is too small. */
function boxStage(moment, changed) {
    const stage = made("div");
    stage.className = "item-stage";
    const picture = made("img");
    picture.src = `${API_BASE}/videos/${encodeURIComponent(moment.video_id)}/frame?at=${moment.at}&width=1280`;
    picture.alt = "The picture to draw a box on";
    picture.draggable = false;
    const outline = made("div");
    outline.className = "item-box hidden";
    stage.append(picture, outline);

    let from = null;
    const drag = event => {
        if (!from) return;
        const box = boxBetween(from, { x: event.clientX, y: event.clientY }, picture.getBoundingClientRect());
        for (const [side, value] of [["left", box.x], ["top", box.y], ["width", box.width], ["height", box.height]]) {
            outline.style[side] = `${value * 100}%`;
        }
        outline.classList.remove("hidden");
        changed(box.width > 0.01 && box.height > 0.01 ? box : null);
    };
    stage.onpointerdown = event => {
        event.preventDefault();
        stage.setPointerCapture?.(event.pointerId);
        from = { x: event.clientX, y: event.clientY };
    };
    stage.onpointermove = drag;
    stage.onpointerup = event => { drag(event); from = null; };
    return stage;
}

/** Opens the window over the page, for work on the picture on screen. Returns its body, or null. */
function openOnPicture(title) {
    const moment = onScreen();
    if (!moment) return null;
    document.getElementById("watchPlayer").pause();
    DETAILS_ID = null;
    document.getElementById("detailsTitle").textContent = title;
    document.getElementById("details").classList.remove("hidden");
    return { moment, body: document.getElementById("detailsBody") };
}

// The picture on screen, to draw a box on. The part that would be sent is shown, and sent only when confirmed.
function findItem() {
    const opened = openOnPicture("Find an item online");
    if (!opened) return;
    const { moment, body } = opened;
    const prepare = made("button", "Show what will be sent");
    prepare.className = "btn-primary";
    prepare.disabled = true;
    const results = made("div");
    let box = null, drawn = 0; // a reply for a box that has since been redrawn is dropped
    const stage = boxStage(moment, next => {
        box = next;
        drawn += 1;
        prepare.disabled = !box;
        results.replaceChildren();
    });

    const post = async (path, chosen) => {
        const res = await fetch(`${API_BASE}/query/${path}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ video_id: moment.video_id, at: moment.at, box: chosen })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "No response received.");
        return data;
    };
    const failed = e => results.replaceChildren(made("p", e.message || "Error connecting to Visi-Agent."));

    prepare.onclick = async () => {
        const chosen = box, mine = drawn;
        results.replaceChildren(made("p", "Preparing..."));
        try {
            const { picture } = await post("find-item/preview", chosen);
            if (mine !== drawn) return;
            const shown = made("img");
            shown.className = "item-sent";
            shown.src = picture;
            shown.alt = "The part that would be sent";
            const send = made("button", "Send this and find it online");
            send.className = "btn-primary";
            send.onclick = async () => {
                send.disabled = true;
                results.append(made("p", "Looking..."));
                try {
                    const data = await post("find-item", chosen);
                    if (mine === drawn) showItem(results, data);
                } catch (e) {
                    if (mine === drawn) failed(e);
                }
            };
            results.replaceChildren(
                made("h4", "This is what will be sent"), shown,
                made("p", "If a face shows, draw the box again to leave it out. Nothing has been sent yet."), send);
        } catch (e) {
            if (mine === drawn) failed(e);
        }
    };

    body.replaceChildren(
        made("p", "Drag a box around the item. Any face that is found is painted black, and you see the result " +
                  "before it goes to the model that reads frames."),
        stage, prepare, results);
}

function showItem(results, data) {
    const sent = made("img");
    sent.className = "item-sent";
    sent.src = data.picture;
    sent.alt = "The part that was sent";
    const links = data.links.map(link => {
        const anchor = made("a", `Search ${link.name}`);
        anchor.href = link.url;
        anchor.target = "_blank";
        anchor.rel = "noopener noreferrer";
        return anchor;
    });
    const list = made("p");
    list.className = "item-links";
    list.append(...links);
    results.replaceChildren(
        made("h4", "What was sent"), sent, made("p", data.description),
        ...(links.length ? [list, made("p", `Searching for "${data.search}". These usually find similar items, not ` +
            "the same one. A link sends those words to that shop when you open it.")] : []));
}

/** Compares the picture on screen with scenes of the other videos, and shows both pictures for each match. */
async function seenBefore() {
    const moment = onScreen();
    if (!moment) return;
    document.getElementById("watchPlayer").pause();
    DETAILS_ID = null;
    document.getElementById("detailsTitle").textContent = "Seen this place before?";
    document.getElementById("details").classList.remove("hidden");
    const body = document.getElementById("detailsBody");
    body.replaceChildren(made("p", "Comparing... The first time, every video is looked through, which takes a while."));

    const post = async (path, extra) => {
        const res = await fetch(`${API_BASE}/memory/${path}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...moment, ...extra })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "No response received.");
        return data;
    };
    const view = (video_id, at, caption) => {
        const figure = made("figure");
        const picture = made("img");
        picture.src = `${API_BASE}/videos/${encodeURIComponent(video_id)}/frame?at=${at}&width=640`;
        picture.alt = caption;
        figure.append(picture, made("figcaption", caption));
        return figure;
    };
    const clock = at => `${Math.floor(at / 60)}:${String(Math.floor(at % 60)).padStart(2, "0")}`;

    let data;
    try {
        data = await post("seen", {});
    } catch (e) {
        return body.replaceChildren(made("p", e.message));
    }
    const verdict = { "likely match": "Likely seen before.", "not sure": "Not sure: something looks alike.",
                      "not seen": "Not seen in the other videos." }[data.verdict];
    const pairs = data.matches.map(match => {
        const pair = made("div");
        pair.className = "seen-pair";
        pair.append(view(moment.video_id, moment.at, `Now, at ${clock(moment.at)}`),
                    view(match.video_id, match.at, `${match.name} at ${clock(match.at)}: ${match.verdict}`));
        return pair;
    });

    const name = made("input");
    name.maxLength = 100;
    name.placeholder = "Name this place";
    name.value = data.label || "";
    const save = made("button", "Save name");
    save.className = "btn-secondary";
    const message = made("span");
    save.onclick = async () => {
        try {
            const saved = await post("label", { label: name.value });
            message.textContent = saved.label ? "Saved." : "Name removed.";
        } catch (e) {
            message.textContent = e.message;
        }
    };
    const naming = made("div");
    naming.className = "eval-controls";
    naming.append(name, save, message);

    body.replaceChildren(
        made("h4", data.label ? `${verdict} You named it "${data.label}".` : verdict), ...pairs, naming,
        made("p", "Faces are painted black before pictures are compared. A match means the pictures look alike, " +
                  "not that it is certainly the same place."));
}

/** Looks for the boxed object in the other videos, by its details, and outlines where it is found. */
function findObject() {
    const opened = openOnPicture("Seen this object before?");
    if (!opened) return;
    const { moment, body } = opened;
    const search = made("button", "Search the other videos");
    search.className = "btn-primary";
    search.disabled = true;
    const results = made("div");
    let box = null, drawn = 0; // a reply for a box that has since been redrawn is dropped
    const stage = boxStage(moment, next => {
        box = next;
        drawn += 1;
        search.disabled = !box;
        results.replaceChildren();
    });
    const clock = at => `${Math.floor(at / 60)}:${String(Math.floor(at % 60)).padStart(2, "0")}`;

    search.onclick = async () => {
        const mine = drawn;
        search.disabled = true;
        results.replaceChildren(made("p", "Searching the other videos, which takes a while..."));
        try {
            const res = await fetch(`${API_BASE}/memory/object`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ ...moment, box })
            });
            const data = await res.json();
            if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "No response received.");
            if (mine !== drawn) return;
            const found = data.matches.map(match => {
                const figure = made("figure");
                const frame = made("div");
                frame.className = "item-stage";
                const picture = made("img");
                picture.src = `${API_BASE}/videos/${encodeURIComponent(match.video_id)}/frame?at=${match.at}&width=640`;
                picture.alt = "Where it was found";
                const outline = made("div");
                outline.className = "item-box";
                for (const [side, value] of [["left", match.box.x], ["top", match.box.y],
                                             ["width", match.box.width], ["height", match.box.height]]) {
                    outline.style[side] = `${value * 100}%`;
                }
                frame.append(picture, outline);
                figure.append(frame, made("figcaption",
                    `${match.name} at ${clock(match.at)}: ${match.verdict} (${match.points} details agree)`));
                return figure;
            });
            results.replaceChildren(made("h4", { "likely match": "Likely seen before.",
                "not sure": "Not sure: some details agree.",
                "not seen": "Not found in the other videos. That does not show it is not there." }[data.verdict]),
                ...found);
        } catch (e) {
            if (mine === drawn) results.replaceChildren(made("p", e.message));
        }
        search.disabled = !box;
    };

    body.replaceChildren(
        made("p", "Drag a box around the object. It works for things with printing, patterns or logos, not plain " +
                  "ones. Everything is compared on this computer."),
        stage, search, results);
}

// Answered from that one frame and the speech around it
async function askAboutMoment(question, moment) {
    const chat = VIDEO_ID;
    appendMessage(question, false);
    document.getElementById("chatInput").value = "";
    setMoment(null);
    const content = appendMessage("Looking...", true).querySelector(".message-content");
    try {
        const res = await fetch(`${API_BASE}/query/look`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ question, video_id: chat,
                                   sources: [{ video_id: moment.video_id, start: moment.at, end: moment.at }] })
        });
        const data = await res.json();
        content.innerText = data.answer ? `From the frames: ${data.answer}`
            : typeof data.detail === "string" ? data.detail : "No response received.";
        if (data.answer) showEvidence(content, data.sources, "");
    } catch (e) {
        content.innerText = "Error connecting to Visi-Agent.";
    }
}

/** Hold the microphone button to speak. The words go into the box to be checked before they are sent. */
function setUpVoice() {
    const button = document.getElementById("micBtn");
    if (!button) return;
    const message = document.getElementById("voiceMessage");
    let held = false, recorder = null;

    async function start() {
        if (held) return;
        held = true;
        const moment = onScreen(); // what the question is about is what was there when it began
        document.querySelectorAll("video").forEach(v => v.pause()); // so that its sound is not recorded
        message.textContent = "Listening... let go when you have finished.";
        let stream;
        try {
            stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        } catch (e) {
            held = false;
            message.textContent = "The microphone could not be used. Allow it for this page and try again.";
            return;
        }
        const release = () => stream.getTracks().forEach(track => track.stop());
        if (!held) { // let go while the browser was still asking for the microphone
            release();
            message.textContent = "Hold the button while you speak.";
            return;
        }
        const pieces = [];
        const chat = VIDEO_ID;
        recorder = new MediaRecorder(stream);
        recorder.ondataavailable = event => pieces.push(event.data);
        recorder.onstop = () => {
            release();
            if (VIDEO_ID === chat) send(new Blob(pieces), moment);
        };
        recorder.start();
    }

    function stop() {
        held = false;
        if (recorder?.state === "recording") recorder.stop();
    }

    async function send(recording, moment) {
        message.textContent = "Turning your words into text...";
        const form = new FormData();
        form.append("audio", recording, "question");
        try {
            const res = await fetch(`${API_BASE}/query/transcribe`, { method: "POST", body: form });
            const data = await res.json();
            if (!data.text) {
                message.textContent = typeof data.detail === "string" ? data.detail : "No response received.";
                return;
            }
            const input = document.getElementById("chatInput");
            input.value = data.text;
            input.focus();
            setMoment(moment);
            message.textContent = "Check the words, then send.";
        } catch (e) {
            message.textContent = "Error connecting to Visi-Agent.";
        }
    }

    button.addEventListener("pointerdown", start);
    for (const event of ["pointerup", "pointerleave", "pointercancel"]) button.addEventListener(event, stop);
    button.addEventListener("keydown", event => {
        if ((event.key === " " || event.key === "Enter") && !event.repeat) { event.preventDefault(); start(); }
    });
    button.addEventListener("keyup", event => {
        if (event.key === " " || event.key === "Enter") stop();
    });
}
setUpVoice();
