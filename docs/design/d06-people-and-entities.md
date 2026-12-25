# D06: Private face matching and entity memory

Purpose: decide how consented people, places and objects are recognised without exposing them (R18, R19).

Status: private face matching built (error rates not measured); entity memory is design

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

**As built (step 15).** The **People** tab, `src/services/face_matching` and `/api/v1/people`.

- Faces are found with YuNet and compared with SFace (both free for commercial use), loaded only from this computer.
  Download them once with `scripts/download_face_models.py`.
- Profiles and embeddings are in `data/people/people.bin`, encrypted with a key made from a passphrase that is sent with
  each request and never saved. A forgotten passphrase loses the database.
- The API has no accounts, so it takes face requests only from this computer and only with the passphrase.
- A video set to Full is refused. One frame every two seconds is looked at, at most 60, and faces that look alike are
  grouped. Results are not saved; `data/people/audit.log` records actions with profile and video IDs, no names.
- Consent is a box the person enrolling ticks. The program cannot check it, and the law on face data, such as India’s
  DPDP Act, is the owner’s to meet.
- **Error rates are not measured.** The threshold is the model authors’. It has only been tried on drawn faces. Run
  `scripts/measure_faces.py` on pictures of people who have consented before relying on it.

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
