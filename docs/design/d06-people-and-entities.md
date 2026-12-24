# D06: Private face matching and entity memory

Purpose: decide how consented people, places and objects are recognised without exposing them (R18, R19).

Status: design, nothing built yet

## Private face matching (R18)

Matching runs entirely on the local machine, as a separate component with no LLM and no network access.

The video itself must also stay local. Matching runs only on videos with the Private or Text only policy, because the Full policy sends frames, including faces, to Gemini.

**Enrolment:** record each person’s consent, detect the face in their images, and store embeddings in an encrypted local index. Several images per person work better than one.

**Matching**

1. Detect faces in sampled frames and track each person.
2. Keep the sharpest views of each track and compute embeddings.
3. Compare with the index using a threshold tested on your own footage.
4. Return **likely match**, **no confident match** or **can’t tell**.
5. Require a person to confirm before acting on a match.

| Tool | Note |
| --- | --- |
| InsightFace (ArcFace) | More accurate; pretrained models are restricted for commercial use, so check the licence |
| face\_recognition (dlib) | Simpler, less accurate |

**Safeguards**

- Download models in advance and verify the component works with the network blocked.
- Keep names, matches and face crops out of prompts, logs and git. Current logs are tracked in git at debug level, so fix that first.
- Restrict who can search, keep an audit record, and delete embeddings when a profile is removed.
- Side views, masks, blur and small faces cause errors, and error rates can differ between groups. No match does not prove absence.
- Check the law that applies to face data, such as India’s DPDP Act.

## Entity memory (R19)

The system keeps a memory of entities across videos, so a user can ask “do we know this?” and see the earlier sighting.

1. Detect entities during processing.
2. Store each one’s embedding, name if known, video and timestamps.
3. Compare the entity on screen with stored ones.
4. Answer with evidence, showing both frames: likely match, not sure, or not seen.

| Entity | How to match | Reliability |
| --- | --- | --- |
| Named things | Names in speech, captions or signs | Good |
| Places and landmarks | Image embeddings and signs | Fair |
| Distinctive objects and logos | Image embeddings, then feature matching | Fair to good |
| Common objects | Same | Poor; identical items cannot be told apart |
| People | Consented profiles only (R18) | Depends on image quality |

- Seeing something before is not the same as knowing its name. A user’s label applies to later matches.
- **People:** do not remember faces of anyone who has not consented, even without names. That would allow tracking strangers across videos.
- Let users merge or split entries to correct mistakes.
- Deleting a video removes its sightings.
