// The People tab: enrolled faces, and searching a video for them. The passphrase stays in its box.

function peopleMessage(text) {
    document.getElementById("peopleMessage").textContent = text;
}

/** A call to the face database. Throws the reason it was refused. */
async function faceRequest(path = "", options = {}) {
    const secret = document.getElementById("facePassphrase").value;
    if (!secret) throw new Error("Type the passphrase first.");
    const res = await fetch(`${API_BASE}/people${path}`, {
        ...options, headers: { ...options.headers, "X-Face-Passphrase": encodeURIComponent(secret) },
    });
    const data = await res.json();
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "The request was not accepted.");
    return data;
}

async function loadPeople() {
    const list = document.getElementById("peopleList");
    list.replaceChildren();
    document.getElementById("faceResults").replaceChildren(); // names must not outlast the passphrase that showed them
    try {
        const people = await faceRequest();
        peopleMessage(people.length ? "" : "Nobody is enrolled.");
        for (const person of people) {
            const remove = element("button", "Delete", "btn-small");
            remove.onclick = () => removePerson(person);
            const line = element("tr");
            const action = element("td");
            action.append(remove);
            line.append(element("td", person.name), element("td", `${person.images} picture(s)`),
                        element("td", `agreed ${person.consented_at.slice(0, 10)}`), action);
            list.append(line);
        }
    } catch (e) {
        peopleMessage(e.message);
    }
}

async function removePerson(person) {
    if (!confirm(`Delete ${person.name} and their face data?`)) return;
    try {
        await faceRequest(`/${encodeURIComponent(person.id)}`, { method: "DELETE" });
        await loadPeople();
    } catch (e) {
        peopleMessage(e.message);
    }
}

async function enrolPerson() {
    const name = document.getElementById("personName").value.trim();
    const images = [...document.getElementById("personImages").files];
    const consent = document.getElementById("personConsent");
    if (!name || !images.length) return peopleMessage("Give a name and at least one picture.");
    if (!consent.checked) return peopleMessage("Enrol only a person who has agreed to it, and tick the box.");
    const form = new FormData();
    form.append("name", name);
    form.append("consent", "true");
    images.forEach(image => form.append("images", image));
    peopleMessage("Enrolling...");
    try {
        await faceRequest("", { method: "POST", body: form });
        document.getElementById("personName").value = "";
        document.getElementById("personImages").value = "";
        consent.checked = false;
        await loadPeople();
    } catch (e) {
        peopleMessage(e.message);
    }
}

async function listVideosToSearch() {
    const select = document.getElementById("faceVideo");
    try {
        const data = await (await fetch(`${API_BASE}/videos/list?limit=100`)).json();
        select.replaceChildren(...data.videos.map(video => {
            const option = element("option", video.filename || video.id);
            option.value = video.id;
            return option;
        }));
    } catch (e) {
        peopleMessage("Could not list the videos.");
    }
}

async function searchFaces() {
    const results = document.getElementById("faceResults");
    const video_id = document.getElementById("faceVideo").value;
    results.replaceChildren();
    if (!video_id) return peopleMessage("Choose a video.");
    peopleMessage("Looking through the video...");
    try {
        const found = await faceRequest("/search", {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ video_id }),
        });
        peopleMessage(found.length ? "" : "No face was found in the sampled frames. That does not show that nobody is in it.");
        results.replaceChildren(...found.map(face => faceCard(video_id, face)));
    } catch (e) {
        peopleMessage(e.message);
    }
}

// A match is a suggestion: the person looking says whether it is right
function faceCard(video_id, face) {
    const card = element("div", undefined, "face-card");
    const picture = element("img");
    picture.src = face.face;
    picture.alt = "A face found in the video";
    const at = `${Math.floor(face.at / 60)}:${String(Math.floor(face.at % 60)).padStart(2, "0")}`;
    const verdict = face.name ? `Likely match: ${face.name} (similarity ${face.score})`
        : face.result === "can't tell" ? `Can't tell. ${face.why}` : "No confident match";
    card.append(picture, element("strong", verdict), element("span", `Clearest at ${at}, seen ${face.times.length} time(s)`));
    if (face.profile_id) {
        const answer = element("span");
        const say = correct => async () => {
            try {
                await faceRequest("/confirm", {
                    method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ video_id, profile_id: face.profile_id, correct }),
                });
                answer.replaceChildren(element("em", correct ? "Confirmed by you" : "Marked as wrong"));
            } catch (e) {
                peopleMessage(e.message);
            }
        };
        const yes = element("button", "Yes, that is them", "btn-small");
        const no = element("button", "No", "btn-small");
        yes.onclick = say(true);
        no.onclick = say(false);
        answer.append(yes, no);
        card.append(answer);
    }
    return card;
}
