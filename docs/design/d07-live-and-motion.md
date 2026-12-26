# D07: Live video, motion analysis and live work assistant

Purpose: keep the design for the future-work requirements (R12, R14, R15, R20).

Status: live video from the computer’s camera built (step 17); motion analysis built and experimental (steps 18 and 19);
the work assistant is future work

## Live video (R12)

**As built (step 17).** The **Live** tab, `src/services/live` and `/api/v1/live`.

- The browser records the camera and microphone in 10-second pieces, each readable on its own, and sends each as it ends.
- Each piece is transcribed on this computer. At most two wait; if more arrive, the oldest is skipped and shown as a gap,
  so the delay stays bounded. Time the camera sent nothing is shown too.
- A question takes its lines from the time it names (“now”, “the last 5 minutes”), or else those nearest in meaning. A
  session starts Private; Text only sends those lines, and Full also the latest picture for questions about now.
- Stop keeps nothing unless the user asks, when the pieces are joined and processed like an upload.
- One session at a time, at most two hours. Words cut at the end of a piece can be lost or garbled; overlapping pieces,
  network cameras (RTSP), rolling summaries and alerts are future work.

A stream never ends, so process small chunks continuously and answer while the index grows. Start by feeding 30-second files through the existing pipeline to get near-live behaviour and find where it falls behind.

| Area | Uploaded video | Live video |
| --- | --- | --- |
| Input | File upload | WebRTC (webcam) or RTSP (camera) |
| Processing | Once | Every 5–15 seconds of footage |
| Transcription | Whole file | Overlapping chunks |
| Index | Built once | Appended continuously |
| Summary | One at the end | Rolling, then combined |
| Page updates | Polling | WebSocket or server-sent events |

- “What is happening now?” reads the newest chunks. “In the last 5 minutes” filters by time.
- Alerts check each new chunk against saved rules.
- If 10 seconds of video takes longer than 10 seconds to process, delay grows. Measure, then drop frames or use smaller models.
- One model request every 10 seconds is 360 an hour. Send frames only on scene changes, or batch them.
- Define retention, handle camera disconnects, and record gaps.
- Replace the in-memory queue with a persistent one and separate transcription and vision workers.

For low-latency conversation about a camera feed, evaluate Google’s Gemini Live API. Searching past footage still needs this index.

## Trajectory prediction and fault detection (R14, R15)

**As built (steps 18 and 19).** The **Motion** tab, `src/services/motion` and `/api/v1/motion`. Experimental: tested only
on drawn clips, not against a referee’s or coach’s labels. Nothing is sent anywhere and no language model is used.

- A pack is a YAML file: targets and their detectors, what the user marks, events, rules, the motion model and the lowest
  frame rate. Two are built in: `line_call` (a ball bouncing in or out) and `parts_in_order` (coloured parts placed in a
  marked area in a set order).
- Detectors (`colour`, `moving`), motion models (`ballistic`, `straight`), events (`bounce`, `arrives`) and rules
  (`position`, `threshold`, `sequence`, `duration`) are registered by name. The owner’s own packs and plugins go in
  `MOTION_PACKS_DIR`; its Python files are run.
- Each verdict is fault, no fault or can’t tell, with its reason, time and pack version. Nothing is judged if the frame
  rate is too low or the camera moved.
- Prediction reports how far the expected path was from the seen one, 0.1, 0.25 and 0.5 seconds ahead.
- Checked further on 2026-12-26 with generated clips (48 bounces a condition: noise, motion blur, dim ball, flicker,
  another mover, shadow) and no wrong call once shadows were left out. On one openly licensed real video of a ball thrown
  by hand, the movement detector missed the bounce because the hand moved too; tracking the ball by its colour found it.
  So the line call needs the ball to be the only large thing moving.
- Limits: everything is measured in the picture, with no calibration to real distances, so there are no heights or speeds
  in metres. A line call assumes the ball touches the floor where it turns upward, which needs a view that shows that
  turn. One object a detector; no pose detection; at most 60 seconds a run; recorded videos only.

Specialised vision tools measure the motion and the language model explains the results. One general pipeline serves many activities, but each activity needs its own definition of correct.

1. Detect and track objects and body poses frame by frame.
2. Map pixels to real positions using known markings.
3. Predict a path (R14) with a physics model, or check measurements against rules (R15).
4. Explain the result with the clip, the measurement, the rule and the uncertainty.

**Generalising through domain packs**

| Shared by all activities | Supplied by each domain pack |
| --- | --- |
| Detection, tracking and pose estimation | Which objects and body points matter |
| Camera calibration method | Field or workspace markings |
| Physics fitting | Motion model, such as drag, spin and bounce |
| Rule checking | Rules and thresholds |
| Explanation and evidence display | Vocabulary and reference examples |

Adding an activity then mostly means adding a pack. Some activities also need a detector trained on their own footage.

- Without a pack, the system may describe what it sees but must not declare a fault.
- A model may draft rules from a rulebook, but a coach or referee should approve them.
- One camera gives weak depth; fast objects need a high frame rate.
- Tactical faults are often opinion and are out of scope at first.

Start with one narrow case and a fixed camera, such as badminton service foot faults. Add a second, different activity to test that the design really generalises.

### Domain pack design

Adding an activity should mean writing a pack, not changing the engine. A pack declares what to track, the markings, camera needs, key events and rules. The values below are illustrative, not official rules.

```yaml
pack: badminton_service
version: 1
detect: [shuttle, player_pose]
markings: [service_line, centre_line]
camera: {view: side, min_fps: 60}
events:
  - name: service_contact
    when: racket meets shuttle
rules:
  - name: contact_too_high
    at: service_contact
    check: height(shuttle) > 1.15 m
    message: Shuttle hit above the legal height
```

|  | Badminton | Cricket | Factory assembly |
| --- | --- | --- | --- |
| Track | Shuttle, players | Ball, bowler’s arm | Hands, parts, tools |
| Key moment | Service contact | Ball release | A step finishing |
| Typical fault | Service too high | Front-foot no-ball | Step skipped or out of order |
| Kind of rule | Measurement | Position | Sequence |

- **Rule kinds:** build in threshold, position, sequence and duration. Judging intent is not supported.
- **Events:** detecting a key moment may need its own model, and is often harder than the rule.
- **Verdicts:** each check returns **fault**, **no fault** or **can’t tell**. A hidden foot or blurry frame must give “can’t tell”.
- **Camera:** refuse to judge when the view or frame rate does not meet the pack’s needs.
- **Trust:** test on clips labelled by a coach or referee, counting missed faults and false alarms. Mark untested packs experimental.
- **Traceability:** store the pack version with every verdict.
- **Language model:** it selects a pack, drafts rules and explains results. Ordinary code measures and decides, so results are repeatable.

## Live work assistant (R20)

**Future work.** Not part of releases 1 to 3.

The assistant watches work in progress and answers by text or voice. It builds on live video (R12), voice questions (R17) and fault detection (R15), and adds screen sharing and reference files.

| Activity | Input | What it could catch | Limit |
| --- | --- | --- | --- |
| Coding | Code files, or screen share | Bugs and design suggestions | Reading code from video is error-prone |
| 3D modelling | Screen share and the model file | Shape and proportion problems | Hidden geometry and dimensions need the file |
| Circuit assembly | Close-up camera and the schematic | Wrong placement, reversed parts, solder bridges | Needs sharp images; cannot see electrical faults |

- Compare with a reference (code, model or schematic) wherever one exists.
- A **fault** needs a rule or reference and shows its evidence. A **suggestion** is model advice and is labelled as such.
- Interrupt only for likely faults. Give suggestions when asked.
- Do not treat its advice as a safety check on powered circuits.
- A shared screen can show passwords and keys. Let the user choose the window and pause sharing, and say what is sent to the model.

Start with circuit assembly: the view is fixed and the schematic defines what is correct.
