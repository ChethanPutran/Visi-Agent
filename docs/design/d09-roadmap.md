# D09: Roadmap and open questions

Purpose: order the work, say when each step is done, and list what is still undecided.

Status: steps 1 to 6 done; step 7 partly (frames of Full videos and sounds, answers not measured); steps 9 and 10 built, not tried on real footage; step 8 done, with no recorded measurement of the answers from frames; steps 11 to 17 built, not tried on real footage

## Roadmap and open questions

| Step | Release | Work | Depends on | Done when |
| --- | --- | --- | --- | --- |
| 1 | 1 | Fix deletion, untrack data and logs, commit current fixes | — | A partial ID deletes nothing |
| 2 | 1 | Catalogue with chunks, and saved jobs | 1 | Existing videos are migrated and jobs survive a restart |
| 3 | 1 | Outbound gate with video policies and a stand-in model | 2 | A Private video causes no outside calls |
| 4 | 1 | Evaluation set | 3 | Tests run without Gemini and include questions the video cannot answer |
| 5 | 1 | Duplicate detection (R5) | 2 | Re-uploading a file returns the existing video |
| 6 | 1 | Multi-video questions (R8) | 2, 3 | An answer names the videos it used |
| 7 | 1 | Visual and sound indexing (R9, R10) | 2, 3 | A question about on-screen content is answered correctly |
| 8 | 1 | Look again at frames, with timestamped evidence (R9) | 7 | Answers link to the moment and frame they rely on |
| 9 | 2 | Partial re-indexing (R6) | 2, 7 | Unchanged chunks are not processed again |
| 10 | 2 | Version comparison (R7) | 9 | Changed time ranges and speech are reported |
| 11 | 2 | Content recreation (R11) | 8 | A shown table is rebuilt and matches the frame |
| 12 | 2 | Event questions with source labels (R16) | 8 | Every claim shows its source, or says it is not stated |
| 13 | 2 | Push-to-talk questions (R17) | 8 | “Who is that?” uses the frame at the time of speaking |
| 14 | 3 | Online item search (R13) | 8 | A confirmed item returns similar products with links |
| 15 | 3 | Private face matching (R18) | 3, access control | Works with the network blocked; error rates measured |
| 16 | 3 | Entity memory (R19) | 6, 7; 15 for people | A repeated place is matched with both frames shown |
| 17 | Future | Live video (R12) and hands-free voice (R17) | 7, 13 | Delay behind the stream stays bounded |
| 18 | Future | Tracking and fault detection, first domain pack (R15) | 2 | Results match a referee on labelled clips |
| 19 | Future | Trajectory prediction (R14) | 18 | Error is measured against actual paths |
| 20 | Future | Live work assistant, circuit assembly first (R20) | 13, 17, 18 | Planted assembly mistakes are caught, with few false alarms |

Open questions:

- [ ] Is this a personal tool, a portfolio project or a product for others?
- [ ] Is each requirement in the right release?
- [ ] What daily limit should the gate put on Gemini calls?
- [ ] How long may videos be, and in which languages?
- [ ] Are separate user libraries needed?

- [ ] Who writes domain packs: developers in YAML, or coaches and supervisors in a visual editor?

## Open topics

Scope, architecture, question routing, the data model and model independence are now covered under Architecture and the roadmap. These topics still need discussion:

| Topic | Question to settle |
| --- | --- |
| Evaluation | Which videos and questions go in the test set, and what score is good enough? |
| Cost and speed | What does an hour of video cost, and how long should users wait? |
| Long videos | How do we search and summarise hours of footage? |
| Misuse | What should the system refuse, beyond tracking people who have not consented? |
| User experience | How do users open evidence, set a policy and report a wrong answer? |
