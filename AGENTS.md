# AGENTS.md: instructions for AI coding agents and contributors (Visi-Agent)

Read this before writing, changing or reviewing code. It applies to people and to every AI agent.

- **Known problems:** [`docs/design/ISSUES.md`](docs/design/ISSUES.md). **Planned work:** [`TODO.md`](TODO.md).
- **What exists today:** [`docs/design/01-audit.md`](docs/design/01-audit.md). Check it before assuming a designed feature
  is built.
- **Design:** [`docs/design/`](docs/design/README.md).

## 1. What this project is

Questions and answers about videos. Upload a video, transcribe it with Whisper, summarise it, then ask questions that a
LangChain agent answers from matching excerpts, with the model chosen for that task (Gemini, AIRouter or another
OpenAI-compatible service). It answers about one video or across several, from what is said and, for videos set to Full,
what is shown.

## 2. Commands

| Task | Command |
|---|---|
| Start the API (127.0.0.1:8000) | `.venv/bin/python main.py` |
| Start the page (127.0.0.1:5000) | `.venv/bin/python frontend/app.py` |
| Run the working tests | `.venv/bin/python -B -m pytest tests/test_repo tests/test_frontend tests/test_services/api tests/test_services/video/test_audio_problems.py tests/test_services/video/test_delete_video.py tests/test_services/video/test_video_records.py tests/test_services/video/test_saved_jobs.py tests/test_services/queue tests/test_services/video/test_chunk_records.py tests/test_services/video/test_duplicates.py tests/test_services/video/test_sounds.py tests/test_services/video/test_versions.py tests/test_services/video/test_replace.py tests/test_services/video/test_video_list.py tests/test_services/video/test_upload_checks.py tests/test_services/video/test_compare.py tests/test_services/video/test_saved_results.py tests/test_services/llm tests/tests_processing/test_chunker.py` |
| Score search on the evaluation set (local) | `.venv/bin/python scripts/evaluate.py` (`--speech` adds transcription; `--videos` scores the videos made by `scripts/make_multi_videos.py`; `--gemini` uses the owner's key: ask first) |
| Check a commit message | `python3 scripts/check_commit_msg.py --title "fix(api): ..."` |

Needs Python 3.11, `ffmpeg` and an env file (`.env.development`). Older tests do not work (ISS-0019); do not run the
whole `tests/` folder. Do not run `scripts/clean_env.sh`: it kills unrelated processes and flushes Redis (ISS-0026).

## 3. Where things are

```
main.py, src/main.py              starts the API
src/services/api_gateway/         FastAPI app, routes, dependencies
src/services/video_ingestion/     upload, queue, status, deletion
src/services/video_processing/    ffmpeg audio, Whisper, frames, summary, chunks
src/services/llm_service/         agent, prompts, search tool, outbound gate, the only model calls
src/services/query_services/      ask and chat history; other queries are stubs
src/shared/                       settings, logging, storage (base interfaces, providers, factories, repository)
frontend/                         Flask page; static/js/app.js calls the API
data/, logs/                      runtime output; never commit new files here
data/catalogue.db                 one record per video (details, processing status) and the jobs still to do
```

## 4. Rules that protect the owner

1. **Do not call Gemini without permission.** The key is the owner's. Tests use a stand-in model, never the real one.
   To run the app without it, set `LLM_MOCK=true`: summaries and answers then quote the transcript.
2. **Never print, log, copy or commit** env files, keys, video content, transcripts or face data.
3. **Private by default.** New code must not send video data to any outside service except through the outbound gate
   (`llm_service/app/gate.py`, [D02](docs/design/d02-architecture.md)). Give every model `callbacks=[gate.handler]`.
4. **Face data never goes to a language model**, a log or git ([D06](docs/design/d06-people-and-entities.md)).
5. **Requirements are never removed.** Mark what does not fit as Future work in [D01](docs/design/d01-requirements.md).
6. Ask before deleting data, rewriting git history or stopping processes you did not start.

## 5. Code

- Make the smallest change that solves the task. No drive-by renames or reformatting.
- Keep the layers: route → service → repository → storage provider. Routes validate and shape responses only. Reach
  storage through `src/shared/storage` interfaces, not file paths.
- Reuse what exists. Add an abstraction only when something needs it now.
- Annotate new functions. Use Pydantic models for request and response bodies.
- Raise specific errors that say what to do. Never hide an error or return an empty result for a failure. Re-raise
  `HTTPException` before a broad `except`.
- Do not block the event loop: run Whisper, ffmpeg and model work in a thread.
- Load heavy models only when needed, one at a time. The current machine has 7 GB of memory.
- Read configuration from `src/shared/config/settings.py`. No machine-specific paths. Unknown env keys are ignored
  silently, so add new keys to the settings class.
- Use the project logger, not `print()`. Comments explain why, not what.
- In JavaScript, use `textContent` for user data. Sanitise Markdown with DOMPurify before using `innerHTML`.
- Keep transcript excerpts attached to every question about a video; without them the model invents answers (ISS-0003).
  Only general chat may go without (`ROUTE_MESSAGES`, [D04](docs/design/d04-questions-and-answers.md)).

## 6. Tests

- Every fix or behaviour change has a test that fails without it.
- Tests use temporary folders, never `data/`. No network, model downloads or Gemini.
- Never weaken or delete a test to make a change pass.
- Check page changes in a browser, or say that you did not.

## 7. Documentation

- **Issues:** each bug, gap or mismatch you find gets a row in `ISSUES.md`. A fix updates the row in the same branch.
- **Design:** a change to architecture or an interface updates its document in `docs/design/`.
- **Status:** a finished feature updates D01, the audit and `TODO.md`.
- A `TODO` comment in code names an `ISS-NNNN` or a `TODO.md` item.

## 8. Git and commit messages

- Commit or push only when asked. Work on a branch, not `main`: `feat/<name>`, `fix/<name>`, `docs/<name>`.
- Stage files by name, not with `git add -A`. Keep one topic per commit.
- **No AI attribution** in commits or pull requests (`Co-Authored-By: <AI>`, "Generated with ..."). The checker rejects it.

```
<type>(<scope>): <what it does, imperative, lower case, no period, 100 characters or fewer>

<optional body: why, and what changed>
```

- **Types:** feat, fix, docs, refactor, perf, test, build, ci, chore, revert, style.
- **Scopes (optional):** api, ingestion, processing, llm, query, storage, catalogue, gate, config, security, frontend,
  design, deps, docker, scripts, tests, ci. The list lives in `scripts/check_commit_msg.py`.
- Name the issue in the body: `Fixes ISS-0001`. For incompatible changes add `!` and a `BREAKING CHANGE:` line.

Good: `fix(storage): delete only the video with the exact id`. Bad: `Updated files.`

Turn the check on once per clone:
`git config core.hooksPath .githooks && git config commit.template .gitmessage`

## 9. Before you say you are done

1. Re-read the diff: right layer, no debug code, no unrelated edits, no secrets or video data.
2. Run the tests for what you changed.
3. Update `ISSUES.md`, `TODO.md` and the design documents.
4. Report what you ran, what failed and what you did not check.
