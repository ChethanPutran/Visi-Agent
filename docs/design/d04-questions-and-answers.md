# D04: Questions and answers

Purpose: decide how multi-video, event and voice questions work, and how answers show evidence and limits (R8, R16, R17).

Status: multi-video questions built; event and voice questions are design

## Multi-video questions (R8)

Keep one index per video and merge the results at question time.

1. Fix the request: the page sends the question and IDs in the body, so the API must accept that shape.
2. Search each selected video’s index, building any that are missing.
3. Merge by similarity score and keep the best few. Scores are comparable because all indexes use one embedding model.
4. Label each excerpt with its video and time, for example `[test.mp4, 12s–18s]`.
5. Leave out excerpts from Private videos, and say so in the answer. Then make one model call, so the answer can name its sources.

Built as above, with these choices:

- The five best matches across the videos are kept. Each index stores pairs of transcript lines, as for one video.
- The list of videos used, left out or not yet processed is added to the answer by the program, not left to the model.
- The gate refuses the call if any video in it is Private. It counts as one call, and each video sent is logged.
- Video file names are sent with the excerpts, as labels.
- No chat history is sent or saved. A mixed history could quote a video that is Private, so follow-up questions do not work yet.
- If every video is Private, or the daily limit is used up, the matching excerpts are quoted and nothing is sent.

Separate indexes make deletion simple. A shared index filtered by `video_id` is worth considering only with hundreds of videos.

## Event questions with source labelling (R16)

For footage of a visit, incident or disaster, each part of an answer says where it came from, or that the video does not say.

| Question | Source | Reliability |
| --- | --- | --- |
| What | Visuals and narration | Good with visual indexing |
| Who | Captions, introductions, narration | Good if named; no face recognition |
| Where | Speech, signs, captions, landmarks | Good if stated; a guess from scenery |
| When | Spoken or on-screen date, file metadata | Often weak |
| How | Footage of the event, narration | Only what was shown or reported |
| Why | A reason given in the video, or outside reporting | Weakest |

> **Where:** A flooded district (on-screen caption, 0:12).\
**When:** Not stated in the video.\
**Why the visit:** To review relief work (narrator, 0:45).

- Label every claim as stated in the video, inferred from the footage, or reported elsewhere.
- Report a stated purpose, but do not guess political motives.
- Do not assign causes or blame for an incident from what is visible.
- Keep outside reporting separate, with its source and date.
- A file date is not the filming date. Old footage is often reshared as new, so optionally check whether frames appeared online earlier.

## Voice questions (R17)

Spoken questions become text and then follow the same path as typed ones. Start with push-to-talk: hold a button, speak, check the text and send.

| Area | Typing | Talking live |
| --- | --- | --- |
| End of question | Send button | Detect a pause |
| Accuracy | As typed | Names and terms may be misheard |
| Noise | None | The video’s audio may be picked up |
| Timing | Rarely matters | Refers to the moment speech started |
| Interrupting | Rare | The answer must stop and listen |
| Reply | Text and tables | Short speech, with tables and frames on screen |

- Each question carries the playback time, so “who is that?” refers to the right frame.
- Show the transcribed text so the user can correct it.
- Hands-free conversation is future work. It needs speech detection, streaming transcription, echo cancellation or headphones, and interruptible replies.
- Evaluate Google’s Gemini Live API for the hands-free stage.

## Answer limits and mitigations

These limits can be reduced but not removed, so every answer should show its evidence and admit uncertainty. The measures below are proposals.

| Limit | Mitigation | What remains |
| --- | --- | --- |
| Names of people | Read name captions; let the user label a speaker once and reuse it | Unlabelled people stay unnamed |
| Sarcasm and intent | Judge words, voice and expression together; show the clip | Still an interpretation |
| Counting | Object detection and tracking, such as YOLO with ByteTrack | Dense or hidden crowds stay estimates |
| Brief or tiny details | Sample more at scene changes; OCR at full resolution; re-examine original frames | Blurred or uncaptured detail is lost |
| Outside claims | Web search with cited sources | Some claims cannot be verified |

**Face recognition** is limited to matching against a private database of people who consented (R18). Strangers are not identified.

**Showing uncertainty**

- Show the timestamp and frame behind each answer.
- Say “likely”, “about” or “I can’t tell” when evidence is weak.
- Include test questions the video cannot answer, and check that the system says so.

Build timestamped evidence and the second look at original frames first. Add object tracking and fact-checking only if users need them.
