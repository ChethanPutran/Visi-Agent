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
        renderStatus(data);
        updateButtons(data.status);
    } catch (e) {
        console.log("No status yet.");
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
        const response = await fetch(`${API_BASE}/query/history/${videoId}`);
        const data = await response.json();

        // Clear the "Loading" message
        container.innerHTML = "";

        if (data.history && data.history.length > 0) {
            data.history.forEach(msg => {
                // Determine if message is AI or User based on your backend schema
                // Assuming schema: { role: "user" | "assistant", content: "..." }
                const isAi = (msg.role === "assistant" || msg.role === "ai");
                appendMessage(msg.content, isAi);
            });
        } else {
            // If no history exists, show the default welcome
            container.innerHTML = `
                <div class="empty-state">
                    <div class="icon-circle"><i class="fas fa-robot"></i></div>
                    <p>No previous chat found for this video. Ask a question to start!</p>
                </div>`;
        }
    } catch (error) {
        console.error("Failed to fetch chat history:", error);
        container.innerHTML = '<div class="empty-state"><p>Could not load chat history.</p></div>';
    }
}

/**
 * Logic-driven button states:
 * - "Process": Enabled ONLY if the video isn't already processing or finished.
 * - "Transcript/Summary": Enabled ONLY if the video is finished.
 */
function updateButtons(status) {
    const processBtn = document.getElementById("processBtn");
    const transcriptBtn = document.getElementById("transcriptBtn");
    const summaryBtn = document.getElementById("summaryBtn");

    const isProcessing = (status === "processing" || status === "queued");
    const isDone = (status === "processed" || status === "failed");
    const hasFailed = (status === "failed");

    // Enable Process button ONLY if it's not currently working and not already done
    processBtn.disabled = (isProcessing || status === "processed");

    // Enable analysis buttons only when finished
    transcriptBtn.disabled = !isDone;
    summaryBtn.disabled = !isDone;
    
    // Visual cue for the process button
    if (isProcessing) {
        processBtn.innerHTML = `<i class="fas fa-spinner fa-spin"></i> Processing...`;
    } else if (hasFailed) {
        processBtn.innerHTML = `↻ Retry Processing`;
    } else if (isDone) {
        processBtn.innerHTML = `<i class="fas fa-check"></i> Processed`;
    } else {
        processBtn.innerHTML = `▶ Process Video`;
    }
}

/**
 * Starts the processing and toggles button states immediately
 */
async function processVideo() {
    if (!VIDEO_ID) return;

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
            if (id === VIDEO_ID) updateButtons(data.status);
            if (!["processed", "failed"].includes(data.status)) return;
        }
        clearInterval(poller);
        WATCHED.delete(id);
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
            </div>
        `;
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
        const res = await fetch(`${API_BASE}/videos/list`);
        const data = await res.json();
        ALL_VIDEOS = data.videos || [];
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

    appendMessage(question, false);
    chatInput.value = "";
    
    const aiMsgObj = appendMessage("Thinking...", true);
    const contentDiv = aiMsgObj.querySelector('.message-content');

    try {
        const payload = VIDEO_ID 
            ? { video_id: VIDEO_ID, question, include_timestamps: true }
            : { question, video_ids: ALL_VIDEOS.map(v => v.id) };
        const endpoint = VIDEO_ID ? `${API_BASE}/query/ask` : `${API_BASE}/query/multi-video`;

        const res = await fetch(endpoint, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        
        const data = await res.json();
        const problem = typeof data.detail === "string" ? data.detail : "No response received.";
        contentDiv.innerText = data.answer || problem;
    } catch (e) { contentDiv.innerText = "Error connecting to Visi-Agent."; }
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
        content.innerHTML = DOMPurify.sanitize(marked.parse(text));
    } else {
        content.textContent = text;
    }
    container.appendChild(wrapper);
    container.scrollTop = container.scrollHeight;
    return wrapper;
}

function resetChat() {
    VIDEO_ID = null;
    localStorage.removeItem("selectedVideo"); // so that a reload stays on all videos
    document.getElementById("videoInfo").classList.add("hidden");
    // Don't leave the video's results on screen
    for (const panel of ["transcript", "summary"]) {
        document.getElementById(`${panel}Section`)?.classList.add("hidden");
    }
    const chatTitle = document.querySelector(".header-info h2");
    if (chatTitle) chatTitle.innerText = "All videos";
    document.getElementById("chatContainer").innerHTML = '<div class="empty-state"><p>Questions now search all videos.</p></div>';
    renderLibrary();
}

// --- Results Fetchers ---

async function fetchTranscript() {
    const res = await fetch(`${API_BASE}/videos/${VIDEO_ID}/transcript`);
    const data = await res.json();
    document.getElementById("transcriptSection").classList.remove("hidden");
    document.getElementById("transcriptOutput").textContent =
        res.ok ? data : data.detail || "Could not load the transcript";
}

async function fetchSummary() {
    const res = await fetch(`${API_BASE}/videos/${VIDEO_ID}/summary`);
    const data = await res.json();
    document.getElementById("summarySection").classList.remove("hidden");
    const output = document.getElementById("summaryOutput");
    if (res.ok) {
        output.innerHTML = DOMPurify.sanitize(marked.parse(data.summary));
    } else {
        output.textContent = data.detail || "Could not load the summary";
    }
}

// Initialize
window.onload = restoreState;