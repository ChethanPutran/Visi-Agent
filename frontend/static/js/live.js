// The Live tab: the camera is recorded in short pieces, each a whole file, and sent as it is finished.

const PIECE_SECONDS = 10;
let LIVE = null; // { id, stream, recorder, timer, number, started, sending }

function liveMessage(text) {
    document.getElementById("liveMessage").textContent = text;
}

async function liveRequest(path, options) {
    const res = await fetch(`${API_BASE}/live${path}`, options);
    const data = await res.json();
    if (!res.ok) {
        const problem = new Error(typeof data.detail === "string" ? data.detail : "The request was not accepted.");
        throw Object.assign(problem, { status: res.status });
    }
    return data;
}

const asJson = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

const liveClock = at => `${Math.floor(at / 60)}:${String(Math.floor(at % 60)).padStart(2, "0")}`;

async function startLive() {
    if (LIVE) return;
    let stream;
    try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640 }, audio: true });
    } catch (e) {
        return liveMessage("The camera or microphone could not be used. Allow them for this page and try again.");
    }
    try {
        const policy = document.getElementById("livePolicy").value;
        const { session_id } = await liveRequest("", asJson("POST", { policy }));
        LIVE = { id: session_id, stream, number: 0, started: performance.now(), sending: Promise.resolve() };
    } catch (e) {
        stream.getTracks().forEach(track => track.stop());
        return liveMessage(e.message);
    }
    const preview = document.getElementById("livePreview");
    preview.srcObject = stream;
    preview.classList.remove("hidden");
    document.getElementById("liveStart").disabled = true;
    document.getElementById("liveStop").disabled = false;
    document.getElementById("liveSaid").replaceChildren();
    document.getElementById("liveAnswers").replaceChildren();
    liveMessage(`Listening. The first words appear after about ${PIECE_SECONDS} seconds.`);
    recordPiece(LIVE);
}

// A new recorder for each piece, so that every piece can be read on its own
function recordPiece(session) {
    const parts = [];
    const start = (performance.now() - session.started) / 1000;
    const recorder = new MediaRecorder(session.stream);
    recorder.ondataavailable = event => parts.push(event.data);
    recorder.onstop = () => {
        const seconds = (performance.now() - session.started) / 1000 - start;
        const number = session.number++;
        if (LIVE === session && !session.stopping) recordPiece(session);
        const form = new FormData();
        form.append("number", number);
        form.append("start", start.toFixed(2));
        form.append("seconds", Math.min(seconds, 60).toFixed(2));
        form.append("piece", new Blob(parts), "piece.webm");
        session.sending = session.sending.then(() => sendPiece(session, form));
    };
    session.recorder = recorder;
    recorder.start();
    session.timer = setTimeout(() => recorder.stop(), PIECE_SECONDS * 1000);
}

async function sendPiece(session, form) {
    try {
        const status = await liveRequest(`/${session.id}/piece`, { method: "POST", body: form });
        if (LIVE === session) showLive(status);
        // The words of this piece are written a little after it arrives
        for (const wait of [2000, 5000]) setTimeout(() => refreshLive(session), wait);
    } catch (e) {
        if (LIVE !== session) return;
        if (e.status === 404 && !session.stopping) return endLive(e.message);
        liveMessage(`A piece could not be sent: ${e.message}`);
    }
}

async function refreshLive(session) {
    if (LIVE !== session || session.stopping) return;
    try {
        const status = await liveRequest(`/${session.id}`);
        if (LIVE === session && !session.stopping) showLive(status);
    } catch (e) {
        if (LIVE !== session || session.stopping) return;
        if (e.status === 404) return endLive(e.message);
        liveMessage(e.message);
    }
}

function showLive(status) {
    const lines = [...status.said.map(s => [s.start, `${liveClock(s.start)}  ${s.text}`]),
                   ...status.gaps.map(g => [g.start, `${liveClock(g.start)}–${liveClock(g.end)}  not heard: ${g.why}`])];
    const box = document.getElementById("liveSaid");
    box.replaceChildren(...lines.sort((a, b) => a[0] - b[0]).map(line => element("p", line[1])));
    box.scrollTop = box.scrollHeight;
    liveMessage(`${liveClock(status.received)} recorded. The words are ${Math.round(status.behind)} seconds behind.`);
}

async function stopLive() {
    const session = LIVE;
    if (!session || session.stopping) return;
    session.stopping = true;
    clearTimeout(session.timer);
    document.getElementById("liveStop").disabled = true;
    liveMessage("Stopping...");
    if (session.recorder.state !== "inactive") {
        await new Promise(done => {
            session.recorder.addEventListener("stop", done, { once: true });
            session.recorder.stop();
        });
    }
    await session.sending;
    releaseCamera(session);
    const keep = document.getElementById("liveKeep").checked;
    try {
        const { video_id } = await liveRequest(`/${session.id}/stop`, asJson("POST", { keep }));
        liveMessage(video_id ? "Stopped. The recording is in the library and is being processed."
                             : "Stopped. Nothing of the session was kept.");
        if (video_id) listVideos();
    } catch (e) {
        if (e.status === 404) return endLive(e.message);
        session.stopping = false;
        document.getElementById("liveStop").disabled = false;
        return liveMessage(e.message);
    }
    LIVE = null;
    document.getElementById("liveStart").disabled = false;
}

function releaseCamera(session) {
    session.stream.getTracks().forEach(track => track.stop());
    document.getElementById("livePreview").classList.add("hidden");
}

// The server no longer has this session, so nothing more can be sent to it: let the camera be started again
function endLive(why) {
    const session = LIVE;
    if (!session) return;
    LIVE = null;
    session.stopping = true;
    clearTimeout(session.timer);
    if (session.recorder.state !== "inactive") session.recorder.stop();
    releaseCamera(session);
    document.getElementById("liveStart").disabled = false;
    document.getElementById("liveStop").disabled = true;
    liveMessage(why);
}

async function changeLivePolicy() {
    if (!LIVE) return;
    try {
        await liveRequest(`/${LIVE.id}/policy`,
                          asJson("PUT", { policy: document.getElementById("livePolicy").value }));
    } catch (e) {
        liveMessage(e.message);
    }
}

async function askLive() {
    const input = document.getElementById("liveQuestion");
    const question = input.value.trim();
    if (!question) return;
    if (!LIVE) return liveMessage("Start the camera first.");
    input.value = "";
    const answer = element("p", "Looking...", "live-answer");
    document.getElementById("liveAnswers").prepend(element("p", question, "live-asked"), answer);
    try {
        answer.textContent = (await liveRequest(`/${LIVE.id}/ask`, asJson("POST", { question }))).answer;
    } catch (e) {
        answer.textContent = e.message;
    }
}
