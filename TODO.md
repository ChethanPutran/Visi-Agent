# TODO: planned work

Planned work that is not a defect. Defects are in [`docs/design/ISSUES.md`](docs/design/ISSUES.md). "Done when" for each
step is in the [roadmap](docs/design/d09-roadmap.md).

Rules: tick an item with its commit or PR when it is done, and link the design document or `ISS-NNNN` it comes from.
Requirements are never removed; work that does not fit this project stays under Future work.

## Owner actions
- [ ] Turn on the commit check in each clone: `git config core.hooksPath .githooks && git config commit.template .gitmessage`.
- [x] Turn on private vulnerability reporting on GitHub; `SECURITY.md` relies on it.
- [ ] Set the daily model call limit, the longest video and the languages to support ([D09](docs/design/d09-roadmap.md)).
  The limit can now be set in the Settings tab; the other two are open.
- [x] Run the evaluation with all four sample videos set to Full (20 of 34 passed, judge correctness 0.61; 2026-12-25).
- [x] Run it again with the wider search (PR #15) and compare: 30 of 34 passed (2026-12-25, `qwen3.7-flash`).

## Release 1: foundation
1. [x] Deletion fix (done in `b33bea3`, ISS-0001), untrack `data/` and `logs/` (ISS-0006), commit the current fixes.
2. [x] Catalogue with chunks, and saved jobs ([D02](docs/design/d02-architecture.md), ISS-0018). Versions of a video come with step 7.
3. [x] Outbound gate with video policies and a stand-in model ([D02](docs/design/d02-architecture.md), ISS-0025).
4. [x] Evaluation set, including questions the video cannot answer (`evaluation/`, `scripts/evaluate.py`). Runs with a
   judge model have scored written answers; the latest, before the wider search: 20 of 34 passed, judge correctness 0.61.
5. [x] Duplicate detection, R5 ([D03](docs/design/d03-duplicates-and-versions.md)).
6. [x] Multi-video questions, R8 ([D04](docs/design/d04-questions-and-answers.md), ISS-0013; PR #9).
7. [ ] Visual and sound indexing, R9 and R10 ([D05](docs/design/d05-visual-and-sound.md), ISS-0015).
   - [x] Frames of Full videos described at each change of scene and searched (PR #10).
   - [ ] Measure the answers to visual questions.
   - [x] Name sounds and music with a local model and search them, R10.
   - [ ] Tone of voice, and measuring the answers about sound, R10.
8. [x] Look again at frames, with timestamped evidence, R9 (PRs #21, #22, #24).
   - [x] Answers show the parts of the video they were given, with a frame of each.
   - [x] Send the original frames to the model again, on request.
   - [x] Play the video from the time shown under an answer.
   - [ ] Measure the answers from frames. Closed by the owner without a recorded measurement.

## Release 2
9. [x] Partial re-indexing, R6 ([D03](docs/design/d03-duplicates-and-versions.md)).
   - [ ] Try it on real edited footage.
10. [x] Version comparison, R7.
   - [ ] Try it on real edited footage.
11. [x] Content recreation, R11 ([D05](docs/design/d05-visual-and-sound.md)).
    - [x] Check with a real model that a shown table is rebuilt and matches the frame (test videos, 2026-12-25).
12. [x] Event questions with source labels, R16 ([D04](docs/design/d04-questions-and-answers.md)).
    - [x] Check with a real model that the cited excerpts support the claims (test videos, 2026-12-25).
13. [x] Push-to-talk questions, R17 ([D04](docs/design/d04-questions-and-answers.md)).
    - [x] Try it with a real model and a recorded voice (2026-12-25).
    - [ ] Try it with a real microphone.

## Release 3
14. [x] Online item search, R13 ([D05](docs/design/d05-visual-and-sound.md)): a boxed item is described and linked to
    shop searches. Comparing pictures and showing prices needs a search service (Future work).
15. [x] Private face matching, R18 ([D06](docs/design/d06-people-and-entities.md)): the People tab, this computer only,
    behind a passphrase. Error rates measured on still photos; still to do: on video of consenting people.
16. [x] Entity memory, R19 ([D06](docs/design/d06-people-and-entities.md)): places and distinctive objects are recognised
    across videos. Limits checked on fixed-camera footage (D06). Still to do: other viewpoints and lighting.

## Added outside the roadmap
- [x] Evaluation tab with retrieval measures, a judge model, cost, saved results and run history (PRs #10, #11); runs that
  survive a reload and can be continued, past runs in detail, and measures grouped by stage (PR #16).
- [x] A choice of provider, model and reasoning level for each task, AIRouter and OpenAI-compatible services
  included ([D04](docs/design/d04-questions-and-answers.md); PR #10).
- [x] Frame descriptions read however the model lays them out (ISS-0046; PR #14).
- [x] Search sends the lines around each match, and more matches across videos (ISS-0047; PR #15).
- [x] General chat answered without searching the videos (ISS-0042; PR #10).
- [x] Page: several uploads at once, thumbnails, Status and History, one screen (PRs #10, #11); processing details,
  model calls, the daily limit, Reprocess and a connecting screen (PR #12).

## Future work
17. [x] Live video, R12, and hands-free voice, R17 ([D07](docs/design/d07-live-and-motion.md)). Still to do: a real camera
    and microphone, overlapping pieces, network cameras.
18. [ ] Tracking and fault detection, R15 ([D07](docs/design/d07-live-and-motion.md)).
    - [x] Engine for activity packs with plugins, two packs and the Motion tab.
    - [ ] Check the calls against clips a referee or coach has labelled; until then the packs stay experimental.
    - [ ] Calibration to real distances, pose detection, and detectors trained for an activity.
19. [ ] Trajectory prediction, R14.
    - [x] Predict the path in the picture and measure its error on each run.
    - [ ] Measure the error on real footage.
20. [ ] Live work assistant, R20.
