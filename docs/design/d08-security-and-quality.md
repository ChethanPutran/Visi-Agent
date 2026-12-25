# D08: Security, quality, cost and reliability

Purpose: list the cross-cutting gaps and the action planned for each. Individual defects are rows in [ISSUES.md](ISSUES.md).

Status: partly done, see the table

## Security, quality, cost and reliability

Deletion is fixed: it accepts only a complete video ID and matches it exactly, with automated tests. Videos, transcripts and logs are no longer tracked in git, and the older copies in the history are only test videos (ISS-0006).

| Area | Gap | Proposed action |
| --- | --- | --- |
| Deletion | Fixed; previously matched part of a file name | Done: requires a full ID and matches it exactly |
| Access | No login and no rate limit; the API listens on `127.0.0.1`, answers to local names and takes requests only from the app’s own page | Build it before exposing beyond one machine |
| Uploads | Non-videos are refused and files over `MAX_UPLOAD_MB` rejected, after they have been received | Refuse an oversized request before receiving it |
| Privacy | Fixed; runtime files were tracked in git | Done: `data/` and `logs/` are ignored. Older copies are test videos and stay in the history (ISS-0006) |
| Answer quality | Search is measured: the answer is among the excerpts for 38 of 42 questions (ISS-0038). On a computer voice, Whisper gets about 6% of words wrong. Written answers are not yet scored | Run `scripts/evaluate.py --gemini`; add questions about real videos |
| Evidence | Sources and confidence always empty | Return clickable timestamps |
| Cost | Fixed for Gemini: there was no limit on model calls | Done: daily cap and cached summaries, enforced by the outbound gate |
| Reliability | Fixed; queued jobs were lost on restart | Done: jobs are saved in the catalogue |
| Testing | Existing tests do not run | Rewrite with a stand-in model |
| Deployment | Dockerfile and dependency list incomplete | Declare all dependencies |
| Long videos | Behaviour untested | Test an hour-long file; summarise in parts |
| Languages | Non-English untested | Confirm which are needed |
