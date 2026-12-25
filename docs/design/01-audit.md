# Audit of the current system

Purpose: say what exists and works today, so nobody assumes a designed feature is built.

Status: current, checked 2026-12-25

## Current system

A Flask page (port 5000) calls a FastAPI service (port 8000), which processes videos in a background worker and stores everything as files under `data/`.

| Part | What it does | Technology |
| --- | --- | --- |
| Frontend | Upload, library, status and events, chat, transcript, summary | Flask, JavaScript |
| API gateway | Routes for videos, queries and health | FastAPI |
| Ingestion | Saves uploads, jobs and chunks, and runs one worker; interrupted jobs are retried | asyncio, SQLite |
| Processing | Extracts audio, transcribes, samples frames, summarises, splits into chunks | ffmpeg, Whisper, OpenCV |
| Question answering | Finds up to 6 matching transcript segments and asks the model | LangChain, FAISS, Gemini |
| Storage | Video details and status; videos, transcripts, summaries, indexes and chat | SQLite (`data/catalogue.db`) for details and status, local files for the rest, keyed by `video_id` |

**Privacy.** Each video is Private, Text only or Full, and Private by default. Only the outbound gate lets a call reach
Gemini, within a daily limit. A Private video gets matching transcript excerpts and no summary.

**Question flow.** The API loads the video’s own FAISS index, building it from the transcript on first use. If the gate allows it, the API sends the closest transcript excerpts with the question and chat to Gemini. The index holds neighbouring segments in pairs, the three best pairs are taken and those that touch are joined, so at most six segments are sent. An index made by an older version is built again on first use. The excerpts are always attached, because the model was seen answering without searching and inventing content.

**Questions across videos.** With no video selected, the page asks across the library. The five best matches from all
indexes go to the model in one call, without chat history, and the answer lists the videos used. Private videos are left
out.

**Evaluation tab.** The page runs the sample questions of the invented café videos against the library. It shows the
words each transcript got wrong, whether search found the lines holding each answer, and, only when asked, Gemini’s
answer graded by expected words. The grading is rough, so read the answers. It also reports the measures listed in
D04; grading by a model is optional and not yet tried with Gemini.

**Working:** upload, recognising a video already uploaded, processing, transcript, summary, single-video questions, saved processing events and chat, library selection, uploading and processing several videos at once, and questions across all videos (no follow-ups).

**Not working or missing:**

- Picture: described only for Full videos, and only when `VISION_MODEL` is set. Not yet tried with a real model. Sound and music are not read.
- Temporal, comparison, search and suggestion queries are empty stubs.
- Detailed health check and the `/api/v1/query/` page return errors.
