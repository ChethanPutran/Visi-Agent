# D01: Requirements and scope

Purpose: list every requirement (R1 to R20) and the release it is planned for. Requirements are never removed; those outside this project are marked Future work.

Status: agreed 2026-12-24; progress checked 2026-12-25

## Summary

Visi-Agent answers natural-language questions about videos. It answers about one video or across several, from what is said and, for videos set to Full, what is shown. This document records that system and the design for sixteen extensions.

Work is split into three releases. Release 1 builds the foundation, duplicate detection, multi-video questions, and visual and sound questions. Live video, motion analysis and the live work assistant are future work.

Duplicate detection (R5) and multi-video questions (R8) are built, and visual questions (R9) partly; the other extensions are not. Every requirement is kept, and those outside this project are marked as future work. Videos are private by default, and nothing leaves the machine unless the video’s policy allows it.

## Requirements and constraints

| ID | Requirement | Planned for |
| --- | --- | --- |
| R1 | Upload, process and ask questions about a video | Working |
| R2 | Transcript and summary, with the summary shown as Markdown | Working; Markdown view not checked visually |
| R3 | Processing history and events survive a page refresh | Working |
| R4 | Any video in the library can be selected | Working |
| R5 | Recognise a video that was already uploaded | Working |
| R6 | Reprocess only the changed parts of an edited video | Release 2; a replaced video redoes only what changed, not yet tried on real footage |
| R7 | Say what changed from an earlier version | Release 2; a replaced video is compared with the one before, not yet tried on real footage |
| R8 | Answer questions across several videos | Working; no follow-ups yet |
| R9 | Answer visual questions | Release 1; frames of Full videos are described and searched, answers show their times and frames and can be checked against the frames; not yet measured |
| R10 | Answer questions about tone and sound | Release 1; sounds other than speech are named locally and searched, not yet measured; tone of voice is not heard |
| R11 | Recreate tables, images and diagrams shown in a video | Release 2; built as a button under an answer's parts, tried on the test videos |
| R12 | Work with live video | Built for the computer’s own camera, tried with a browser’s test camera and a recorded voice |
| R13 | Find an item shown in a video, such as a dress, online | Release 3; built as a box drawn on the picture that gives shop search links, tried on a drawn test clip |
| R14 | Predict how an object, such as a ball, will move | Built in the Motion tab, in picture coordinates, tried on drawn clips only |
| R15 | Find faults in a performance, such as a foul or poor technique | Built as activity packs (ball in or out, parts in order), experimental: not checked against a referee |
| R16 | Answer who, what, where, when, why and how about events, naming the source | Release 2; built as a checkbox on questions, tried on the test videos |
| R17 | Ask questions by voice while watching | Release 2 for push-to-talk, and hands-free with a wake word, both tried with recorded or synthesised voice, not a real microphone |
| R18 | Check whether a person in a video is in a private face database, without sending data to an LLM | Release 3; built in the People tab, error rates measured on still photos, not on video |
| R19 | Recognise a place, object or consented person seen in earlier videos | Release 3; places built and tried on drawn test clips, consented people through R18; objects with printing or patterns by a drawn box |
| R20 | Watch live work, such as coding, 3D modelling or circuit assembly, and report faults and suggestions | Future work |

**Constraint:** testing must not spend the owner’s Gemini key without permission. Use a stand-in model for automated tests.

**Why some are future work:** R12 and R20 need continuous processing that this machine probably cannot sustain with local vision. R14 and R15, beyond what is built, need their own models, camera calibration and labelled footage. The architecture leaves room for all four.
