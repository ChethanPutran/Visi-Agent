// Hands-free questions: say "computer" and the question. The browser notices when somebody is
// speaking; each utterance is turned into text on this computer and dropped unless it starts with the word.

const QUIET_AFTER = 1.5;   // seconds of quiet that end an utterance
const LONGEST = 20;        // seconds
const RENEW = 3;           // a recorder that has heard nothing is replaced, so that little quiet is sent
const QUIETEST = 0.02;     // level below which nothing counts as speech

/** What to do with the recording now running: "renew" it, "finish" it, or carry on (null). */
function hearing(state, level, now) {
    state.floor = state.floor === undefined ? level : Math.min(state.floor * 1.01 + 0.0001, level); // the room's noise
    if (level > Math.max(QUIETEST, state.floor * 3)) {
        state.spoke ??= now;
        state.last = now;
    }
    if (state.spoke === undefined) return now - state.started > RENEW ? "renew" : null;
    return now - state.last > QUIET_AFTER || now - state.spoke > LONGEST ? "finish" : null;
}

/** The question after the wake word, or null if the words were not meant for the program. */
function afterWakeWord(words) {
    const asked = words.match(/^\W*(?:(?:hey|ok|okay)\W+)?computer\b\W*(.*)$/is);
    return asked ? asked[1].trim() : null;
}

let LISTENING = null; // { stream, context, timer, recorder }

async function toggleHandsFree(on) {
    const message = document.getElementById("voiceMessage");
    if (!on) return stopListening();
    let stream;
    try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true } });
    } catch (e) {
        document.getElementById("handsFree").checked = false;
        message.textContent = "The microphone could not be used. Allow it for this page and try again.";
        return;
    }
    const context = new AudioContext();
    const analyser = context.createAnalyser();
    context.createMediaStreamSource(stream).connect(analyser);
    const samples = new Float32Array(analyser.fftSize);
    const session = LISTENING = { stream, context };
    message.textContent = 'Listening. Say "computer" and then your question.';

    let state, pieces, moment, busy = false;
    const record = () => {
        state = { started: performance.now() / 1000, floor: state?.floor };
        pieces = [];
        const mine = pieces;
        session.recorder = new MediaRecorder(stream);
        session.recorder.ondataavailable = event => mine.push(event.data);
        session.recorder.start();
    };
    const finish = wanted => new Promise(done => {
        const recorder = session.recorder, mine = pieces;
        recorder.onstop = () => done(wanted ? new Blob(mine) : null);
        recorder.stop();
    });
    record();

    session.timer = setInterval(async () => {
        if (busy) return;
        analyser.getFloatTimeDomainData(samples);
        const level = Math.sqrt(samples.reduce((sum, v) => sum + v * v, 0) / samples.length);
        const spokeBefore = state.spoke;
        const step = hearing(state, level, performance.now() / 1000);
        if (spokeBefore === undefined && state.spoke !== undefined) moment = onScreen();
        if (!step) return;
        busy = true; // nothing is recorded while an utterance is dealt with
        const recording = await finish(step === "finish");
        if (recording && LISTENING === session) await answerSpoken(recording, moment);
        busy = false;
        if (LISTENING === session) record();
    }, 100);
}

function stopListening() {
    const session = LISTENING;
    LISTENING = null;
    if (!session) return;
    clearInterval(session.timer);
    if (session.recorder.state === "recording") {
        session.recorder.onstop = null;
        session.recorder.stop();
    }
    session.stream.getTracks().forEach(track => track.stop());
    session.context.close();
    document.getElementById("voiceMessage").textContent = "";
}

async function answerSpoken(recording, moment) {
    const message = document.getElementById("voiceMessage");
    const form = new FormData();
    form.append("audio", recording, "question");
    try {
        const res = await fetch(`${API_BASE}/query/transcribe`, { method: "POST", body: form });
        const data = await res.json();
        const question = data.text ? afterWakeWord(data.text) : null;
        if (question === null) return; // not meant for the program: nothing is shown or kept
        if (!question) {
            message.textContent = 'Say "computer" and your question in one go.';
            return;
        }
        document.querySelectorAll("video").forEach(v => v.pause());
        message.textContent = `Heard: ${question}`;
        document.getElementById("chatInput").value = question;
        setMoment(moment);
        await handleSendMessage();
    } catch (e) {
        message.textContent = "Error connecting to Visi-Agent.";
    }
}
