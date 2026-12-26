# D03: Duplicates, partial re-indexing and versions

Purpose: decide how repeated and edited videos are recognised, reprocessed and compared (R5, R6, R7).

Status: duplicate detection, partial re-indexing and version comparison built, on generated clips only

## Duplicates, edited videos and versions

### Duplicate uploads (R5)

Built: identical files are recognised by their hash, and re-encoded copies by their chunks.

1. Compute a SHA-256 hash of the file at upload and save it in the metadata.
2. On a match, discard the new file, return the existing video and show “Already uploaded”.
3. Backfill hashes for videos uploaded earlier.

This catches identical files, including renamed ones. A re-encoded copy is caught by comparing picture chunks and
5-second sound windows: both must match for 90% of the time. Speech chunks are not used for this, because a re-encode can
move a pause cut. The copy is stored and the page asks whether to use the earlier video instead. A change to less than
about a tenth of a video can still be reported as a copy. `scripts/make_test_videos.py` makes variants to check this.

### Partial re-indexing (R6)

Split a video into chunks, fingerprint each, and redo only those that differ. A **Replace video** action tells the system which video is being updated.

Example: a 60-second video edited from 30s to 45s, with fixed 10-second chunks for simplicity.

| Chunk | Fingerprint | Action |
| --- | --- | --- |
| 0–30s (three chunks) | Same | Reuse |
| 30–40s | Different | Redo |
| 40–50s | Different | Redo |
| 50–60s | Same | Reuse |

Each version has a manifest:

```json
{"video_id": "abc", "version": 2,
 "speech": [{"id": "s4", "start": 31.2, "end": 38.9, "hash": "9f2…", "changed_in": 2}],
 "picture": [{"id": "p3", "start": 30.0, "end": 45.0, "hash": "a41…", "changed_in": 2}]}
```

- Speech and picture have separate chunks. Fingerprint decoded audio and frames with perceptual hashes, not file bytes.
- Inserted or cut footage shifts later chunks. Split at pauses or scene changes and align the hash lists like a text diff.
- Transcribe a few seconds beyond each changed chunk so sentences are not cut.
- Keep replaced chunks for comparison. Search only the current manifest’s chunks.
- A chunk shared by versions is deleted only when nothing references it.

Built so far: chunks and their fingerprints. On re-encoded copies of two test videos, matching chunks differed in at most
15% of bits and unrelated ones in at least 36%, so a threshold near 25% fits. Check it on more footage before relying on
it. A stretch with no pause or scene change is cut by length, so an edit inside it can also change the chunks after it.
- Refresh the summary after any change (one Gemini call, if the policy allows it).

Built: **Replace video** in the library (`POST /api/v1/videos/{id}/replace`) keeps the video's ID, sets the old file and
everything found in it aside under `data/versions/{id}/`, and clears its chat. Processing then matches speech and picture
chunks in order, wherever they moved to, and transcribes, listens to and describes only the changed stretches, hearing 3
seconds beyond each. The summary is made again. It has been tested on generated clips with a stand-in for Whisper, not on
real edited footage. There is no version manifest or time-offset record yet: each version keeps its own results.

### Version comparison (R7)

After indexing a new version, ordinary code compares the manifests and saves the differences. The values below are invented for illustration.

```json
{"from": 1, "to": 2, "changes": [
  {"type": "modified", "start": 30, "end": 45,
   "before": "We save enterprises 40% on their budget.",
   "after": "We save enterprises 58% on their budget."}
]}
```

Built: a video is compared with the version it replaced once it has been processed. Speech is compared word by word, and
picture by its chunks, with the frame descriptions while the video is Full. The record is listed in the video's details,
served at `GET /api/v1/videos/{id}/changes`, and sent with a question that asks what changed. That is recognised by its
wording (changed, different, edited, new or previous version), not by a `compare_versions` tool, because the agent does
not call tools reliably. Only the last replaced version is compared.

The change type is `modified`, `added` or `removed`. A `compare_versions` tool supplies this record to the model, and the app fetches it directly for change questions. Ignore punctuation and capitals when comparing speech. Without frame descriptions, report that the picture changed but not how.

Tried on 2026-12-26 with a generated spoken video that had a sentence cut, one added and one re-voiced: the stitched
transcript and the reported changes matched the edit. Real edited footage is still untried.
