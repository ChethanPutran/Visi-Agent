# TODO: planned work

Planned work that is not a defect. Defects are in [`docs/design/ISSUES.md`](docs/design/ISSUES.md). "Done when" for each
step is in the [roadmap](docs/design/d09-roadmap.md).

Rules: tick an item with its commit or PR when it is done, and link the design document or `ISS-NNNN` it comes from.
Requirements are never removed; work that does not fit this project stays under Future work.

## Owner actions
- [ ] Decide whether to remove the videos and transcripts from the pushed git history (ISS-0006).
- [ ] Turn on the commit check in each clone: `git config core.hooksPath .githooks && git config commit.template .gitmessage`.
- [ ] Turn on private vulnerability reporting on GitHub; `SECURITY.md` relies on it.
- [ ] Choose a licence. The repository has none.
- [ ] Set the daily Gemini limit, the longest video and the languages to support ([D09](docs/design/d09-roadmap.md)).

## Release 1: foundation
1. [ ] Deletion fix (done in `b33bea3`, ISS-0001), untrack `data/` and `logs/` (ISS-0006), commit the current fixes.
2. [ ] Catalogue with chunks, and saved jobs ([D02](docs/design/d02-architecture.md), ISS-0018).
3. [ ] Outbound gate with video policies and a stand-in model ([D02](docs/design/d02-architecture.md), ISS-0025).
4. [ ] Evaluation set, including questions the video cannot answer (ISS-0019).
5. [ ] Duplicate detection, R5 ([D03](docs/design/d03-duplicates-and-versions.md)).
6. [ ] Multi-video questions, R8 ([D04](docs/design/d04-questions-and-answers.md), ISS-0013).
7. [ ] Visual and sound indexing, R9 and R10 ([D05](docs/design/d05-visual-and-sound.md), ISS-0015).
8. [ ] Look again at frames, with timestamped evidence, R9.

## Release 2
9. [ ] Partial re-indexing, R6 ([D03](docs/design/d03-duplicates-and-versions.md)).
10. [ ] Version comparison, R7.
11. [ ] Content recreation, R11 ([D05](docs/design/d05-visual-and-sound.md)).
12. [ ] Event questions with source labels, R16 ([D04](docs/design/d04-questions-and-answers.md)).
13. [ ] Push-to-talk questions, R17.

## Release 3
14. [ ] Online item search, R13 ([D05](docs/design/d05-visual-and-sound.md)).
15. [ ] Private face matching, R18 ([D06](docs/design/d06-people-and-entities.md)); needs working access control (ISS-0007).
16. [ ] Entity memory, R19.

## Future work
17. [ ] Live video, R12, and hands-free voice, R17 ([D07](docs/design/d07-live-and-motion.md)).
18. [ ] Tracking and fault detection, R15.
19. [ ] Trajectory prediction, R14.
20. [ ] Live work assistant, R20.
