# D02: Architecture

Purpose: define the paths, the catalogue, the outbound gate and the privacy policy that every feature builds on.

Status: video records, saved jobs, chunks, the privacy policy and the outbound gate for Gemini built; the rest is design

## Architecture

The system is one modular program with a separate worker process. Four paths share one catalogue, and a single outbound gate controls everything sent outside.

```mermaid
flowchart TB
    out["Gemini, web and item search"] <--> gate["<b>Outbound gate</b><br/>Checks the video policy and daily cap, caches, and logs what was sent"]
    gate <--> index["<b>Index</b><br/>Batch jobs, one model at a time"]
    gate <--> ask["<b>Ask</b><br/>Search, look at frames, answer"]
    gate <--> measure["<b>Measure</b> (future work)<br/>Track motion in a short clip"]
    gate <--> live["<b>Live</b> (future work)<br/>Streams, sessions and alerts"]
    index <--> cat["<b>Catalogue</b><br/>Videos, versions, chunks, observations, frames and jobs"]
    ask <--> cat
    measure <--> cat
    live <--> cat
    cat -->|"frames in, no results back"| private["<b>Private zone (R18)</b><br/>Face matching with no network and its own store"]
    classDef future stroke-dasharray: 5 4
    class measure,live future
```

### Why four paths

The requirements are six kinds of work, not twenty separate features.

| Kind of work | Requirements | Handled by |
| --- | --- | --- |
| Index ahead of time | R1, R2, R5, R6, R9, R10, R19 | Index path |
| Search and compare | R7, R8, R16 | Ask path |
| Look again at original frames | R11, R13, detailed R9 | Ask path |
| Measure motion | R14, R15 | Measure path (future work) |
| React live | R12, R20, hands-free R17 | Live path (future work) |
| Keep private | R18, people in R19 | Private zone |

R3 and R4 are met by the frontend and saved status. Push-to-talk (R17) only turns speech into text for the ask path.

### Privacy policy per video

Each video has a policy, chosen at upload and checked by the gate. The default is Private.

| Policy | May be sent outside | What works |
| --- | --- | --- |
| Private | Nothing | Local transcript, on-screen text and search. Questions return matching excerpts with times, not a written answer |
| Text only | Transcript excerpts and descriptions | Written answers and summaries |
| Full | Also selected frames, audio and clips | Everything in scope |

- Existing videos become Private until their owner changes them.
- Changing to a stricter policy stops future sending. It cannot recall what was already sent.
- Face-matching results are never sent, under any policy.

### Outbound gate

No other module may call Gemini, web search or item search. The gate checks the policy and daily cap, returns a cached result when it has one, and logs what kind of data was sent without its content. It also hides the model behind one interface, so models can be swapped and tests use a stand-in.

Built so far (`llm_service/app/gate.py`): the check is attached to the model itself, so every call is checked and counted,
including the several that one question can make. A call made without a policy check is refused. The limit is
`GEMINI_DAILY_LIMIT` (50), counted per local day. Summaries are cached by transcript; answers are not, because the chat
history makes each request different. Retries inside the Google client are not counted. Full sends the same as Text only
until frame analysis is built. Web and item search do not exist yet. A call that covers several videos is refused if any of them is Private, counts once toward the limit and is logged for each video.

### Catalogue

Built so far: one record per video with its details and processing status, imported at startup from the older JSON
files, which are left in place. Jobs are saved too: one interrupted by a restart is retried twice, reusing the saved
transcript and summary. This assumes a single server process.

Each video is also split into speech chunks at pauses and picture chunks at scene changes, 30 seconds at most, each with a
fingerprint (`processors/chunker.py`). Older videos are split in the background at startup. Nothing reads the chunks yet:
duplicate detection and re-indexing are the first users. Versions and observations are not built.

SQLite holds the records, files hold media, and FAISS holds the search indexes. Speech and picture have separate chunks, because speech breaks at pauses and pictures at scene changes. Everything found in a video is an observation:

```json
{"id": "o91", "chunk_id": "p3", "offset_start": 2.0, "offset_end": 4.5,
 "type": "visual", "content": "Presenter points at a chart",
 "data": {}, "producer": "describer@1", "confidence": 0.8,
 "evidence": {"frame": 3.1, "box": [120, 80, 60, 60]},
 "derived_from": []}
```

- Times are offsets within a chunk. The version manifest gives the chunk’s position, so inserted footage does not break later records.
- `derived_from` shows which results are out of date when a chunk changes.
- Each `type` has a defined shape for `data`, checked when written.
- Entities and their links, dense motion tracks, and face data are stored separately.

### How a question is answered

1. **Route.** Plain code handles clear cases, such as “what changed?” or a time range. The model chooses a tool for the rest.
2. **Search** speech, visual and sound observations, taking some of each.
3. **Look** at the original frames when the records are not detailed enough and the policy allows it.
4. **Answer** with timestamps and source labels.
5. **Check** that every cited observation exists. If nothing supports an answer, say the video does not show it.

### Alternatives considered

| Option | For | Against |
| --- | --- | --- |
| Extend the current layout | Least work now | Each feature needs edits in many places; no privacy boundary |
| **Modular program with a worker (chosen)** | One codebase, clear boundaries, suits one developer | Features cannot be scaled separately |
| Microservices | Independent scaling | Heavy to run, with no current need |

Move from SQLite to Postgres if several people use the system at once.

### Limits of the current machine

- It has 7 GB of memory, about 3 GB of it free when measured, and a 2 GB GPU. Heavy models run one at a time.
- A 96-second video took about 25 seconds to transcribe. An hour would take about 16 minutes if that scales evenly, which is untested.
- The app loads the CLIP model at startup but no longer uses it. Stop loading it.

### When something fails

- Jobs are saved, and each can be retried safely because results are keyed by chunk and processor version.
- If Gemini is unavailable or the cap is reached, transcripts and search still work, and the answer says why it is limited.
