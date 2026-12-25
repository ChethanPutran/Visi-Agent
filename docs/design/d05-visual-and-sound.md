# D05: Visual and sound content

Purpose: decide how pictures and sound are indexed, recreated and used to find items online (R9, R10, R11, R13).

Status: visual indexing built for Full videos, sounds named locally for every video, recreation and item search on
request; tone and other local tools are design

## Visual, sound and recreating content

### Visual and sound indexing (R9, R10)

Turn what is seen and heard into timestamped observations once, during processing, and index them beside the transcript. A reply that cannot be read is asked for once more, half the frames at a time. For videos with the Full policy, send Gemini selected frames and audio **chunk by chunk**, never the whole video, and ask for entries like this:

```json
{"start": 30, "end": 40,
 "visual": "A presenter points at a chart",
 "on_screen_text": "Save 58%",
 "sound": "Upbeat music, one speaker, enthusiastic"}
```

Working by chunk lets an edited video reuse unchanged results. Group several chunks into one request to save quota. Descriptions cannot foresee every question, so detailed questions look again at the original frames.

Built so far: one frame per change of scene (at most 24), sent eight to a request to `VISION_MODEL`. Descriptions and
on-screen text are saved with the video, indexed beside the speech while it stays Full (text on screen on its own as well), and deleted with it. Sound and
music are not read, and other videos get no visual index.

Sound, as built: a local Audio Spectrogram Transformer trained on AudioSet (`SOUND_MODEL`, about 350 MB, downloaded once)
names what it hears in each 10 seconds of every video, leaving speech to the transcript. The names are saved with the
video, searched beside the speech (the best one is always sent), and deleted with it. They are words, so a Text only or
Full video may send them; a Private video sends nothing. Audio itself is never sent. Tone of voice and the name of a
piece of music are not heard. How well questions about sound are answered is not measured.

For Private and Text only videos, use local tools, run one at a time:

| Need | Tool | Limit |
| --- | --- | --- |
| Pick frames | OpenCV scene-change detection | Needs tuning |
| Describe frames | BLIP or similar | Slow on CPU, basic captions |
| On-screen text | Tesseract OCR | Needs clear text |
| Speakers | pyannote.audio | Numbered speakers, not names |
| Music and sounds | YAMNet or similar | Broad labels |
| Tone of voice | Speech emotion model | Least reliable |

Save the entries per video, mark them `visual` or `sound`, and retrieve some of each type so speech does not crowd them out. Reprocess existing videos.

### Recreating tables, images and diagrams (R11)

Depends on visual indexing.

Built as a **Recreate** button under each part an answer was given, not as an agent tool: asking to see the table finds
the part through the frame descriptions, and the button rebuilds it. If processing found text on screen in the part, the
scene with the most is used. Six frames are taken at up to 1920 pixels wide and the one with the most detail is sent, with the speech within ten seconds, in one call to the
frame-reading model. Only Full videos send it. The result is saved with the video and deleted with it or when it is
replaced. The page draws Mermaid diagrams, shows the frame beside the result and offers the text to copy. LaTeX and CSV
are shown as text, not typeset or downloaded, and a table that scrolls across several parts is not joined. Tried with a
real model on the test videos.

1. Find the timestamp through the visual descriptions and on-screen text.
2. Extract full-resolution frames with ffmpeg and pick the sharpest, most complete one.
3. Send it, with the nearby transcript, to the model with a format-specific prompt.
4. Show the result beside the original frame, and cache it.

| Source | Output |
| --- | --- |
| Table | Markdown or CSV |
| Architecture or flowchart | Mermaid diagram |
| Code | Code block |
| Equation | LaTeX |
| Chart | Estimated values, labelled as estimates |
| Photo or artwork | The original frame |

This needs a `recreate_visual` tool, an exception to the 1–2 sentence answer limit, Markdown rendering for new chat replies, and Mermaid in the frontend. Mark unreadable parts instead of guessing. Use several frames for scrolling tables or diagrams that build up.

## Finding items online (R13)

A user can point to something in a video, such as a dress, and get similar products with links. It depends on visual indexing.

> **User:** I like the dress the woman in red is wearing. Can you find it online?\
**System:** Here is the frame at 0:42. Is this the one?

As built (step 14):

1. In the Watch player the user pauses, chooses **Find an item** and drags a box around the item. Nobody is identified from a
   description or a face.
2. The frame is read again at up to 1920 pixels wide. Faces are found on this computer (YuNet) and painted black. If
   they cannot be checked for, or the box is mostly a face, nothing is sent.
3. The result is shown to the user. Only when they confirm it does the boxed part go to the frame-reading model, through
   the outbound gate, for videos set to Full.
4. The model describes the item and gives search words. The program builds links to Google Shopping, Amazon and
   Flipkart from those words; no address from a model or a video is used. Nothing is saved.

A visual product search service, which would compare the pictures themselves and give prices, is Future work: it needs
a paid service and a key.

- Results are usually similar items. Do not call one an exact match without evidence.
- Blur, lighting and partial views weaken results.
- Searching a text description is easier to build but much less accurate.
- **Privacy:** send only the cropped item, never the face, so the search cannot identify the wearer.
