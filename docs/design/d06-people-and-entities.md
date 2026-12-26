# D06: Private face matching and entity memory

Purpose: decide how consented people, places and objects are recognised without exposing them (R18, R19).

Status: private face matching built (error rates measured on still photos only); entity memory built for places and for distinctive objects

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
- **Error rates** were measured on Labeled Faces in the Wild, still news photos, with three pictures for each enrolled
  person and as many strangers. A match needs 0.45; the model authors’ 0.363 is still used to group a video’s faces.

  | Enrolled | Threshold | Enrolled person named | Wrong name | Stranger given a name |
  | --- | --- | --- | --- | --- |
  | 100 | 0.363 | 99.3% | 0% | 14.3% |
  | 100 | 0.45 | 98.7% | 0% | 1.0% |
  | 55, other people | 0.45 | 98.8% | 0% | 0% |

  Video is blurrier and faces turn more, and rates can differ between groups of people, so measure again with
  `scripts/measure_faces.py` on pictures like yours.

| Tool | Note |
| --- | --- |
| InsightFace (ArcFace) | More accurate; pretrained models are restricted for commercial use, so check the licence |
| face\_recognition (dlib) | Simpler, less accurate |

**Safeguards**

- Download models in advance and verify the component works with the network blocked. Checked on 2026-12-26 by tracing
  system calls while enrolling and matching a drawn face: the component opened no network connection.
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

**As built (step 16), places only.** **Seen this place before?** under the Watch player, `src/services/entity_memory` and
`/api/v1/memory`.

- The picture on screen is compared with the first frame of each scene of the other videos, using image embeddings made
  on this computer (DINOv2 small, Apache 2.0, downloaded once). Nothing is sent. Faces are painted black first.
- A video’s scenes are embedded the first time a search needs them and kept in `data/entities/`; deleting or replacing
  the video removes them.
- The answer is likely match, not sure or not seen, with both frames. Plain pictures are not compared.
- A name the user gives a place is used for later likely matches, and can be changed or removed.
- The limits (0.90 likely, 0.75 not sure) came from the drawn test clips. Checked on 2026-12-26 on openly licensed
  footage (parts of five fixed-camera videos, and cropped, tilted and darkened copies): of 22 pairs showing the same
  place, 20 were likely matches and 2 not sure; all 134 pairs of different places scored below 0.50. The limits stay.
  Not checked: the same place filmed from a clearly different position, or in other light or another season.
- **Seen this object before?** takes a box drawn on the picture and looks for its fine details (SIFT) in the scenes of
  the other videos, keeping those that agree on one placement, and outlines where it is. 25 agreeing details is a likely
  match and 15 not sure, set from drawn labels. Plain things cannot be matched, and identical products cannot be told
  apart. Nothing is saved, so each search reads the videos again. On the same footage, boxing 72 parts of the frames:
  none of 741 searches in other places gave a hit, and every hit in the same place was in the right spot (61 of 123
  searches found it; the rest include parts cropped away, things that moved and plain areas).
- **Future work:** detecting entities during processing, and merging or splitting entries. Named things are already found by searching what is said and
  shown; people only through private face matching.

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
