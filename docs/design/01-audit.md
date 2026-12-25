# Audit of the current system

Purpose: say what exists and works today, so nobody assumes a designed feature is built.

Status: current, checked 2026-12-25

## Current system

A Flask page (port 5000) calls a FastAPI service (port 8000), which processes videos in a background worker and stores everything as files under `data/`.

| Part | What it does | Technology |
| --- | --- | --- |
| Frontend | Chat, Evaluation and Settings tabs; upload, library with thumbnails, status, history and run details, transcript, summary | Flask, JavaScript |
| API gateway | Routes for videos, queries, evaluation, settings and health | FastAPI |
| Ingestion | Saves uploads, jobs and chunks, and runs one worker; interrupted jobs are retried | asyncio, SQLite |
| Processing | Extracts audio, transcribes, describes the frames of Full videos, summarises, splits into chunks | ffmpeg, Whisper, OpenCV, a vision model |
| Question answering | Decides whether the videos are needed, finds the closest transcript excerpts and asks the model | LangChain, FAISS, Gemini, AIRouter or another OpenAI-compatible service |
| Storage | Video details and status; videos, transcripts, summaries, indexes and chat | SQLite (`data/catalogue.db`) for details and status, local files for the rest, keyed by `video_id` |

**Privacy.** Each video is Private, Text only or Full, and Private by default. Only the outbound gate lets a call reach
a model, within a daily limit set in the Settings tab. Frames are sent only for Full videos. A Private video gets matching transcript excerpts and no summary.

**Finding an item.** A box drawn on the picture of a Full video is described by the frame-reading model, with faces found
on this computer painted black first, and linked to searches in three shops.

**People.** Enrolled faces are matched on this computer only, for videos set to Private or Text only, behind a
passphrase ([D06](d06-people-and-entities.md)).

**Places.** The picture on screen can be compared with scenes of the other videos, on this computer, with faces
covered ([D06](d06-people-and-entities.md)).

**Question flow.** The API loads the video’s own FAISS index, building it from the transcript on first use. A greeting or thanks gets a fixed reply. Otherwise, if the gate allows it, the model is first asked whether the videos are needed; if they are, the API sends the closest transcript excerpts with the question and chat. The index holds neighbouring segments in pairs, the three best pairs are taken, each with one segment on either side, and those that touch are joined, so at most twelve segments are sent. An index made by an older version is built again on first use. For a question about a video the excerpts are always attached, because the model was seen answering without searching and inventing content.

**Questions across videos.** With no video selected, the page asks across the library. The thirty best matches from all
indexes go to the model in one call, without chat history, and the answer lists the videos used. Private videos are left
out.

**Evaluation tab.** The page runs the sample questions of the invented café videos against the library. It shows the
words each transcript got wrong, whether search found the lines holding each answer and, only when asked, the model’s
answer graded by expected words and optionally by a judge model, with latency and cost. Results and every “Run all” are
kept. “Run all” is done by the backend, an interrupted run can be continued, a past run can be opened, and measures
are grouped into end to end, processing, retrieval, generation and cost. The latest judged run: 20 of 34 passed, judge correctness 0.61, before
the search was widened.

**Working:** upload, recognising a video already uploaded, processing and reprocessing, transcript, summary, a choice of model for each task, the model calls of each run, single-video questions, saved processing events and chat, library selection, uploading and processing several videos at once, and questions across all videos (no follow-ups).

**Not working or missing:**

- Picture: described only for Full videos, and only when a model is set for reading frames. It has run on real models, but how well visual questions are answered is not measured. Sounds other than speech are named by a local model and searched; how well questions about them are answered is not measured, and tone of voice is not heard.
- Temporal, comparison, search and suggestion queries are empty stubs.
- Detailed health check and the `/api/v1/query/` page return errors.
