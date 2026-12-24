# Issues

Bugs, mismatches between docs and code, missing protections and technical debt. Planned work that is not a defect goes
in [`TODO.md`](../../TODO.md).

Rules:
- **IDs:** one row per issue, `ISS-NNNN`, never reused. To close an issue, change its Status and name the commit or PR.
  Do not delete rows.
- **Type:** `bug` (wrong behaviour), `mismatch` (docs or settings do not match the code), `gap` (missing test, error
  handling or protection), `debt`, or `doc`.
- **Severity:** High, Medium or Low.
- **Evidence:** a failing test, a reproduced run, or a code path that was read. Do not file a guess as a `bug`.
- **Fixes:** update the row in the same branch, with the cause, the change and the test that proves it. If no test proves
  it, say so.
- Never put secrets, video content or personal data in a row.

| ID | Type | Severity | Module / document | Finding | Evidence | Suggested fix | Status |
|---|---|---|---|---|---|---|---|
| ISS-0001 | bug | High | [d08](d08-security-and-quality.md) | Deleting a video matched part of a file name, so a partial ID could delete other videos. | 16 of 17 new tests failed on the old code | Require a complete ID and match it exactly | Fixed 2026-12-24 in `b33bea3`: `VideoRepository.delete_video_data`. Test: `tests/test_services/video/test_delete_video.py` |
| ISS-0002 | bug | High | `src/services/llm_service` | The API could not start: a syntax error, a wrong class name and wrong constructor arguments. | Startup tracebacks | Correct the wiring in `api_gateway/app/main.py` and `llm_service.py` | Fixed 2026-12-24 in `b33bea3`. Checked by running the app; no automated test |
| ISS-0003 | bug | High | [d04](d04-questions-and-answers.md) | Answers were invented because the agent did not reliably call its search tool. | A wrong answer about a real video | Attach matching transcript excerpts to every question | Fixed 2026-12-24 in `b33bea3`: `VideoAnalyticsAgent.chat`. Checked with three questions on one video; no automated test |
| ISS-0004 | bug | Medium | `src/services/video_ingestion` | Processing events and chat were lost on refresh or restart. | Reproduced in the app | Save them in `data/status/` and `data/chat/` | Fixed 2026-12-24 in `b33bea3`. Checked across a restart; no automated test |
| ISS-0005 | bug | Medium | `frontend/` | The transcript showed as `[object Object]`, errors were hidden, and only part of a library row could be clicked. | Reported by the user | Correct the rendering and make the whole row clickable | Fixed 2026-12-24 in `b33bea3`. Row selection checked in a headless browser; the Markdown summary, event cards and Retry button were not |
| ISS-0006 | gap | High | [d08](d08-security-and-quality.md) | Videos, transcripts, summaries and logs are tracked in git and are in the pushed history. | `git ls-files data logs`; `origin/main` | Ignore and untrack `data/` and `logs/`. Separately decide whether to rewrite the history | Partly fixed 2026-12-24: ignored and untracked on `fix/startup-and-project-docs`. Open: older copies are still in the pushed history |
| ISS-0007 | mismatch | High | [d08](d08-security-and-quality.md) | `REQUIRE_AUTH` and `RATE_LIMIT_ENABLED` do nothing: no code reads them and the auth and rate-limit middleware is never added. Turning them on gives false confidence. | `settings.py:73,76`; no other use in `src/` | Wire them in, or remove them until they work | Open |
| ISS-0008 | gap | High | `api_gateway/app/main.py` | The whole `data/` folder is served at `/static` without a login, including transcripts and chat history. | A transcript under `/static/transcripts/` returned 200 | Mount only the thumbnails; serve video through a checked route | Open |
| ISS-0009 | gap | Medium | `settings.py` | The default host is `0.0.0.0`, so without an env file the unprotected API listens on every network interface. | `settings.py:65` | Default to `127.0.0.1` | Open |
| ISS-0010 | gap | Medium | `frontend/static/js/app.js` | File names and the user's own messages are inserted as HTML without escaping, so a crafted file name could run a script. | `listVideos` (`v.filename`) and `appendMessage` (`text`) put raw values in `innerHTML`; read, not exploited | Use `textContent` for both | Open |
| ISS-0011 | bug | Low | `api_gateway/app/routes/video_routes.py` | Uploading a file that is not a video returns 500 instead of 400. | Reproduced: `500 {"detail":"400: File must be a video"}` | Re-raise `HTTPException` before the broad `except`; check the other routes | Open |
| ISS-0012 | gap | Medium | [d08](d08-security-and-quality.md) | Uploads have no size limit, and only the declared content type is checked. | `video_routes.py`, `upload_video` | Limit the size and verify the file with ffprobe | Open |
| ISS-0013 | bug | Medium | [d04](d04-questions-and-answers.md) | Multi-video questions fail with 422: the page sends a JSON body but the route expects `question` as a query parameter. The handler behind it is empty. | `query_routes.py:200`; `query_service.py` `query_multiple_videos` | Accept a request model, then build R8 | Open |
| ISS-0014 | gap | Low | [01-audit](01-audit.md) | Temporal, comparison, search and suggestion queries are stubs that return `{}`. | `query_service.py:86-121` | Build them with their requirement, or return 501 until then | Open |
| ISS-0015 | gap | Medium | [d05](d05-visual-and-sound.md) | Frames are never described: `use_llm` is off and only the first batch of frames is read, so answers use speech only. | `frame_analyzer.py` | Replace with visual indexing (R9) | Open |
| ISS-0016 | bug | Low | `api_gateway/app/routes/health_routes.py` | The detailed health check returns 503 because it reads a setting that does not exist. | Reproduced; `settings.STORAGE_TYPE` | Use `STORAGE_PROVIDER`; the unused `config_routes.py` has the same error | Open |
| ISS-0017 | bug | Low | `api_gateway/app/routes` | `/api/v1/query/` returns 500: its template folder `src/backend/api/templates` does not exist. `home_routes.py` has the same problem. | Reproduced | Remove both pages; Flask serves the UI | Open |
| ISS-0018 | gap | Medium | `video_ingestion` | Queued jobs are held in memory and lost on restart. | `video_service.py`; interrupted jobs are now detected but not resumed | Saved jobs (D02, roadmap step 2) | Open |
| ISS-0019 | gap | Medium | `tests/` | Three of the five older test files cannot be imported or parsed on Python 3.11. The other two load but were not run. | `pytest --collect-only`: 3 errors | Rewrite with a stand-in model; never call Gemini | Open |
| ISS-0020 | mismatch | Medium | `pyproject.toml` | A clean install cannot run the app: `pydantic-settings`, `torch`, `transformers`, `pillow`, `psutil`, `python-multipart`, `faiss-cpu`, `sentence-transformers` and others are not declared. | Packages added by hand to `.venv` | Declare them and test a clean install | Open |
| ISS-0021 | bug | Medium | `Dockerfile` | The image cannot be built: it installs `requirements.txt`, which does not exist, and never installs ffmpeg. | `Dockerfile:11`; read, not built | Install from `pyproject.toml` and add ffmpeg | Open |
| ISS-0022 | debt | Medium | `api_gateway/app/main.py` | `DATA_DIR` is a hardcoded absolute path to one machine. | `main.py:29` | Read it from settings | Open |
| ISS-0023 | debt | Low | `video_pipeline.py` | The CLIP model is loaded at startup but no longer used, which costs memory and start time. | `video_pipeline.py:31-32` | Stop loading it | Open |
| ISS-0024 | bug | Low | `chroma_provider.py` | The Chroma provider lacks abstract methods of `VectorStoreProvider`, so it cannot be created. | Compared with `base_vector_store.py`; read, not run | Add the methods or remove the provider | Open |
| ISS-0025 | gap | Medium | [d08](d08-security-and-quality.md) | Nothing limits or counts Gemini calls. | No cap in `settings.py` or `llm_service` | Outbound gate (D02, roadmap step 3) | Open |
| ISS-0026 | debt | Medium | `scripts/clean_env.sh` | The script force-kills every `main.py`, uvicorn and ffmpeg process, removes the user's IPC semaphores and flushes all of Redis. | `scripts/clean_env.sh:7-34` | Stop only what this project started | Open |
| ISS-0027 | doc | Low | `ReadMe.md`, `doc/` | The ReadMe describes `.env`, Streamlit and old routes, and `doc/` describes earlier ideas. `scripts/run_tests.sh` and `scripts/run.sh` call missing files. | Compared with the code | Rewrite the ReadMe; archive or remove the rest | Open |
| ISS-0028 | debt | Low | repo | `visi_agent.egg-info/` and `.vscode/` are tracked although they are generated or personal. | `git ls-files` | Ignore and untrack them | Fixed 2026-12-24: ignored and untracked on `fix/startup-and-project-docs` |
| ISS-0029 | gap | Low | `frontend/app.py` | The page always runs in Flask debug mode, whose debugger can run code if the port is ever exposed. It listens on 127.0.0.1 only. | `frontend/app.py:14` | Turn debug on only in development | Open |
