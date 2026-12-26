// The Motion tab: mark the picture, then see what the chosen activity's rules say. Nothing leaves this computer.

let MOTION = { packs: [], clicked: [] };

const motionSay = text => { document.getElementById("motionAsk").textContent = text; };

const motionPack = () => MOTION.packs.find(p => p.name === document.getElementById("motionPack").value);

// The points still to be clicked, one entry each, in order
const motionWanted = () => (motionPack()?.markings || []).flatMap(m => Array(m.points).fill(m));

async function openMotion() {
    try {
        const [packs, videos] = await Promise.all(["/motion/packs", "/videos/list?limit=100"].map(
            async path => (await fetch(`${API_BASE}${path}`)).json()));
        MOTION.packs = packs.packs;
        const options = (items, value, label) => items.map(item => {
            const option = element("option", label(item));
            option.value = value(item);
            return option;
        });
        document.getElementById("motionPack").replaceChildren(...options(MOTION.packs, p => p.name, p => p.title));
        document.getElementById("motionVideo").replaceChildren(
            ...options(videos.videos, v => v.id, v => v.filename || v.id));
        chooseMotionPack();
        showMotionPicture();
    } catch (e) {
        motionSay("Could not load the activities. Restart the backend to use this tab.");
    }
}

function chooseMotionPack() {
    MOTION.clicked = [];
    const pack = motionPack();
    document.getElementById("motionAbout").textContent = pack ? pack.description : "";
    document.getElementById("motionResults").replaceChildren();
    drawMotion();
    askForPoint();
}

function showMotionPicture() {
    const video = document.getElementById("motionVideo").value;
    if (!video) return;
    const at = Number(document.getElementById("motionStart").value) || 0;
    document.getElementById("motionPicture").src =
        `${API_BASE}/videos/${encodeURIComponent(video)}/frame?at=${at}&width=1280`;
    document.getElementById("motionResults").replaceChildren();
    drawMotion();
}

function askForPoint() {
    const next = motionWanted()[MOTION.clicked.length];
    motionSay(next ? `Click on the picture: ${next.ask.toLowerCase()}.` : "Marked. Press Judge.");
    document.getElementById("motionRun").disabled = Boolean(next);
}

function markMotion(event) {
    if (MOTION.clicked.length >= motionWanted().length) return;
    const area = event.target.getBoundingClientRect();
    const within = (value, size) => Math.min(Math.max(value / size, 0), 1);
    MOTION.clicked.push([within(event.clientX - area.left, area.width), within(event.clientY - area.top, area.height)]);
    drawMotion();
    askForPoint();
}

function motionMarkings() {
    const markings = {};
    motionWanted().forEach((marking, i) => {
        if (MOTION.clicked[i]) (markings[marking.name] ||= []).push(MOTION.clicked[i]);
    });
    return markings;
}

function shape(tag, className, attributes) {
    const made = document.createElementNS("http://www.w3.org/2000/svg", tag);
    made.setAttribute("class", className);
    for (const [name, value] of Object.entries(attributes)) made.setAttribute(name, value);
    return made;
}

const dot = (className, [x, y]) => shape("path", className, { d: `M ${x} ${y} l 0.0001 0` });
const path = (className, points) => shape("polyline", className, { points: points.map(p => p.join(",")).join(" ") });

function drawMotion(report) {
    const shapes = [];
    for (const [name, points] of Object.entries(motionMarkings())) {
        const marking = motionPack().markings.find(m => m.name === name);
        points.forEach(point => shapes.push(dot("motion-point motion-mark", point)));
        if (points.length === 2) {
            const [[x1, y1], [x2, y2]] = points;
            shapes.push(marking.kind === "zone"
                ? path("motion-mark", [[x1, y1], [x2, y1], [x2, y2], [x1, y2], [x1, y1]])
                : path("motion-mark", points));
        }
    }
    if (report) {
        for (const track of Object.values(report.tracks)) shapes.push(path("motion-track", track.map(p => [p[1], p[2]])));
        if (report.prediction?.path.length) {
            shapes.push(path("motion-predicted", report.prediction.path.map(p => [p[1], p[2]])));
        }
        report.events.forEach(event => shapes.push(dot("motion-event", [event.x, event.y])));
    }
    document.getElementById("motionDrawing").replaceChildren(...shapes);
}

async function runMotion() {
    const video = document.getElementById("motionVideo").value;
    const end = document.getElementById("motionEnd").value;
    const button = document.getElementById("motionRun");
    const results = document.getElementById("motionResults");
    button.disabled = true;
    motionSay("Judging...");
    try {
        const res = await fetch(`${API_BASE}/motion/${encodeURIComponent(video)}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ pack: motionPack().name, markings: motionMarkings(),
                                   start: Number(document.getElementById("motionStart").value) || 0,
                                   end: end === "" ? null : Number(end) }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "The request was not accepted.");
        showMotion(data, video);
        motionSay("Done.");
    } catch (e) {
        results.replaceChildren();
        motionSay(e.message);
    }
    button.disabled = false;
}

function showMotion(report, video) {
    drawMotion(report);
    const results = document.getElementById("motionResults");
    const list = element("ul");
    for (const verdict of report.verdicts) {
        const item = element("li", `${verdict.says || verdict.outcome}: ${verdict.why} `);
        if (verdict.time !== null) {
            const play = element("button", `Play from ${verdict.time.toFixed(1)} s`, "btn-small");
            const start = Math.max(verdict.time - 1, 0);
            play.onclick = () => playFrom(results, `${API_BASE}/videos/${encodeURIComponent(video)}/file#t=${start}`, start);
            item.append(play);
        }
        list.append(item);
    }
    results.replaceChildren(element("h3", "Calls"), report.verdicts.length ? list : element("p",
        "Nothing to call: none of the moments this activity looks for was seen."));
    const share = Object.entries(report.seen).map(([name, part]) => `${name} in ${Math.round(part * 100)}% of frames`);
    results.append(element("p", `Found: ${share.join(", ")}. Activity version ${report.version}.`, "eval-expected"));
    const errors = report.prediction?.errors || [];
    if (errors.length) {
        results.append(element("p", "Predicted path (dashed): distance from where it then went, on a picture " +
            `${report.size[0]} pixels wide: ` + errors.map(e =>
                `${e.mean.toFixed(1)} pixels ${e.ahead} s ahead`).join(", ") + ".", "eval-expected"));
    }
}
