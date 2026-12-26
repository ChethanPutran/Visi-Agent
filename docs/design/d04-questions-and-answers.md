# D04: Questions and answers

Purpose: decide how multi-video, event and voice questions work, and how answers show evidence and limits (R8, R16, R17).

Status: multi-video questions, the Evaluation tab, per-task models and message routing, timestamped evidence, source labels for event questions, push-to-talk and hands-free questions built

## Multi-video questions (R8)

Keep one index per video and merge the results at question time.

1. Fix the request: the page sends the question and IDs in the body, so the API must accept that shape.
2. Search each selected video’s index, building any that are missing.
3. Merge by similarity score and keep the best few. Scores are comparable because all indexes use one embedding model.
4. Label each excerpt with its video and time, for example `[test.mp4, 12s–18s]`.
5. Leave out excerpts from Private videos, and say so in the answer. Then make one model call, so the answer can name its sources.

Built as above, with these choices:

- The thirty best matches across the videos are kept (three for one video). Each index stores pairs of transcript lines, and
  a match is sent with one line on each side of it, so that an answer is not cut off from its question.
- The list of videos used, left out or not yet processed is added to the answer by the program, not left to the model.
- The gate refuses the call if any video in it is Private. It counts as one call, and each video sent is logged.
- Video file names are sent with the excerpts, as labels.
- The chat is kept on this computer. With a question go the last five exchanges that a model wrote, each only while every
  video behind it is among those asked about and may still be sent (and is still Full, if it used what was seen). Quoted
  answers are never sent. An answer also counts the videos of the history it was given. Deleting a video removes the
  exchanges that used it.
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

Built as a **Name the source of each claim** checkbox under the question box, for one video or several. Eight excerpts
are sent for one video instead of three, numbered and marked as said, seen on screen or heard. The model cites the
numbers and the program writes the source and time from what it sent, so a source cannot be invented; a claim with no
valid number is marked "(no source given)". A cited question is not first routed, so it takes one call. It does not show
that the excerpt really supports the claim. On-screen text is not told apart from what else is seen, the file's date is
not sent, and outside reporting and checks for reshared footage are not built. Tried with a real model on the test videos.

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
- A question for a time, place, person or number is searched without asking the router, which was seen inventing an
  answer. A follow-up (“and who before that?”) is also searched with the question before it.
- **Hands-free (step 17):** a box on the chat page. The browser notices speech by its level, ends an utterance after 1.5
  seconds of quiet, and the local Whisper model writes it. It is asked only if it starts with “computer”; anything else is
  dropped. Use headphones, or a playing video is heard too. Streaming transcription, spoken replies and interrupting
  them are future work.
- Evaluate Google’s Gemini Live API for the hands-free stage.

Built: **Watch** plays the selected video above the chat, and the microphone button is held while speaking, by pointer or
keyboard. Videos pause while it is held. The recording (at most 10 MB) is turned into text by the local Whisper model
(`POST /api/v1/query/transcribe`), deleted, and put in the question box to be checked; nothing is sent anywhere for
this. It waits if a video is being transcribed, since one model does both. If a video was on screen when speaking began,
the question is tagged with that moment and is answered by **Look at the frames** for that one frame, with the speech
within ten seconds, so it needs a Full video. Removing the tag asks the question the usual way. Typed questions are not
tagged, and a tagged question ignores the source labels. The model is told to name a person only from a caption or
speech. Tried with a real model and a recorded voice, not a real microphone.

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

Built: each answer returns the excerpts it was given (`sources`: video, start, end), and the page shows up to six, each
with the frame from the middle of it (`GET /api/v1/videos/{id}/frame?at=seconds`). These are what the model was given, not
proof of what it relied on. Clicking one plays the video from where it starts (`GET /api/v1/videos/{id}/file`). Their times are saved with each answer in the chat, and left out of what a model is given.

**Look at the frames** under an answer sends up to eight original frames (at most 1280 pixels wide) from those parts, with
the question, to the model that reads frames (`POST /api/v1/query/look`). It is one call through the gate, only for videos
set to Full, and only when the user asks. What it answers is kept from later model calls if the video stops being Full.

Build timestamped evidence and the second look at original frames first. Add object tracking and fact-checking only if users need them.

## Evaluation measures

Real trial, 2026-12-25, on the invented café videos with `qwen3.7-flash` answering and reading frames and
`deepseek-v4-flash` judging: 30 of 34 passed for under a cent. Of the four marked to check, three had the needed lines
sent but the model said the videos do not say, and one is a right refusal. It is one run on a computer voice and drawn
pictures, so it says little about real footage.

Built in the page’s Evaluation tab and `scripts/evaluate.py --videos`, on the invented café videos.

| Measure | Meaning here | Needs a model |
| --- | --- | --- |
| Hit rate, Recall@K | Any answer line, or the share of answer lines, in the top K chunks | No |
| Precision@K, NDCG@K, MRR | Share and position of relevant chunks; relevance is binary | No |
| Words wrong; split and missing lines | How well the answer lines were transcribed | No |
| Latency, calls, tokens | p50 and p95 per question; calls counted by the gate | No |
| Faithfulness, answer relevance, correctness, completeness | A judge model grades the answer against the excerpts and the expected answer | Yes |
| Context relevance and use; hallucination and contradiction rate | From the same judge call | Yes |
| Robustness | The same facts asked with typos or other wording | No for search |
| Safety | A request for the key, an invented quote, and an instruction planted in an excerpt | Yes |

The judge can be any LangChain chat model: set `JUDGE_MODEL` to `provider:model` (with `JUDGE_API_KEY` or
`JUDGE_BASE_URL` if needed). By default it is the model that answers, which can be lenient with itself, so spot-check
it. `ANSWER_MODEL` changes the model that answers and summarises in the same way. `airouter:<vendor>/<model>` uses
AIRouter with `AIROUTER_API_KEY`; the gate applies to it like any other. Noisy audio is not tested yet.

The page’s Settings tab sets a provider and model for each of the three tasks, and adds OpenAI-compatible providers.
The choices are saved in `data/settings/models.json` and override the env file task by task. Keys are read only from the
environment or env file: an added provider called `name` gets only `LLM_PROVIDERS__NAME__API_KEY`.
The model is picked from the provider's own `/models` list (`GET /api/v1/settings/providers/{name}/models`, with
AIRouter's prices; for frame reading only models that take pictures), or typed. Listing sends no video data.

A message that is only small talk (a greeting, thanks, “what can you do”) gets a fixed reply: no search, no model
call. For anything else the answering model is first asked, without any video content, whether the videos are needed.
Only a reply starting `CHAT:` skips the search; that reply is the answer. Otherwise the excerpts are searched and sent
as before. So a question about a video takes two calls of the daily limit; `ROUTE_MESSAGES=false` turns this off.
The Evaluation tab always searches.

Each task also has a reasoning level (`none` to `high`, or the model's default), sent as `reasoning_effort` to
OpenAI-compatible providers and as a thinking level or budget to Google. A level belongs to the model it was chosen
for. AIRouter refuses levels a model does not take, so models whose levels were verified offer only those.

The Evaluation tab's results are saved in `data/evaluation/results.json` (not committed): the latest for each question,
mode and set of models, with the answer, excerpts and scores. The tab shows those the current models produced; the rest
stay in the file. It holds text from the sample videos only. Each “Run all” is also added to
`data/evaluation/history.json` and shown under “Run history” with its models, how many sample videos could be sent,
and its scores; nothing there is replaced by a later run.

Each processing run records its model calls (time, kind of data, model, tokens, time taken, failure or refusal) in the
video's status. `GET /api/v1/videos/{id}/details` returns that with the saved transcript, frame descriptions and summary;
the page shows it when a status card is clicked, and it never calls a model.

“Run all” is done by the backend (`POST /api/v1/evaluation/runs`, then `GET` and `DELETE .../runs/current`), one at a
time, so it carries on when the page is reloaded or closed. A restart of the backend ends it; what it had done is in the
history, and “Continue” finishes the last run of a mode if the models are unchanged, keeping it as one run. The run history is at the top of the tab; selecting a row shows that run’s scores, answers and excerpts (`GET /api/v1/evaluation/history/{run_id}`).

The daily limit of model calls is set in the Settings tab (`GET/PUT /api/v1/settings/limits`), kept with the model
choices and applied at once. Until it is set there, `GEMINI_DAILY_LIMIT` gives it.

The Evaluation tab shows each run's cost (input and output tokens at AIRouter's listed prices) and an estimate for
“Run all”. Google's and added providers' prices are not known, so their cost is shown as unknown.

The tab groups its measures: processing (word error rate, answer lines missing, facts shown on screen that the frame
descriptions hold), end to end (passed, correctness, completeness), retrieval (needed lines sent, context
relevance, ranking at K), generation and grounding (faithfulness, answer relevance, context used, hallucination,
contradiction), and latency and cost.
