# Visi-Agent

Ask questions about your videos in plain language.

Upload a video, and Visi-Agent transcribes it, optionally describes what is shown in it, and answers your questions from
the matching parts. It answers about one video or across several. Videos are private until you say otherwise.

## What it does

- Transcribes speech on your machine with Whisper.
- Describes the frames at each change of scene and reads the text in them, for videos set to **Full**.
- Summarises each video and answers questions about it, or across your whole library, naming the videos used.
- Lets you choose the provider and model for each task: Gemini, AIRouter or any OpenAI-compatible service.
- Shows what each processing run did, including its model calls and tokens.
- Measures its own quality on sample questions (the **Evaluation** tab).
- Answers about your camera and microphone while they are running (the **Live** tab).
- Calls a ball in or out, or checks that parts were placed in order, from a camera that stays still (the **Motion**
  tab; experimental, on your machine only).

Not built yet: questions about timing or order, comparing videos, tone of voice, follow-up questions across videos,
and any login. See [`TODO.md`](TODO.md) and the [known issues](docs/design/ISSUES.md).

> There is no authentication. Run it on your own machine only; see [`SECURITY.md`](SECURITY.md).

## Setup

You need **Python 3.11**, **ffmpeg** (`sudo apt install ffmpeg`) and, for answers from a model, an API key.

```bash
git clone https://github.com/ChethanPutran/Visi-Agent.git
cd Visi-Agent
python3.11 -m venv .venv
source .venv/bin/activate

# Without a GPU, install the much smaller CPU build of torch first
pip install torch --index-url https://download.pytorch.org/whl/cpu

pip install -e ".[test]"
```

Put your settings in `.env.development`. Never commit this file.

```env
# One key is enough: the one for the provider you use
GEMINI_API_KEY=
AIROUTER_API_KEY=

# To try the app with no key and no model calls: answers and summaries quote the transcript
LLM_MOCK=false
# Model calls allowed each day; it can also be changed in the Settings tab
GEMINI_DAILY_LIMIT=50
```

Gemini is used unless you choose something else in the Settings tab or with `ANSWER_MODEL=provider:model`, for example
`airouter:alibaba/qwen3.7-flash`. The first run downloads the speech and search models into `data/models/`.

### With Docker

The image holds the API only; run the page on your machine. There is no login, so publish the port to this machine only.

```bash
docker build -t visi-agent .
docker run --rm -p 127.0.0.1:8000:8000 -v "$PWD/data:/app/data" --env-file .env.development visi-agent
```

## Run

Start each in its own terminal, from the project folder:

```bash
.venv/bin/python main.py            # API on http://127.0.0.1:8000 (its documentation is at /docs)
.venv/bin/python frontend/app.py    # page on http://127.0.0.1:5000
```

## First use

1. Open http://127.0.0.1:5000 and upload one or more videos.
2. Choose each video's privacy. It decides what may leave your machine:

   | Privacy | Sent to the model you chose |
   |---|---|
   | **Private** (default) | Nothing. Questions are answered with matching transcript excerpts, and there is no summary. |
   | **Text only** | The transcript (for the summary), excerpts, the video's name, your questions and chat |
   | **Full** | Also frames of the video |

3. Process the video. To have frames read, set it to Full and choose a model for reading frames in Settings first.
4. Click a video and ask about it, or ask with no video selected to search them all.

## Evaluation

The Evaluation tab runs sample questions about four invented videos of a café and groups the results by stage, so you can
see whether a wrong answer comes from processing, retrieval or generation. **Search only** sends nothing; the other two
modes use your key.

The videos are not in the repository. Make them with `scripts/make_multi_videos.py`, which needs its own environment with
`piper-tts` and a voice (the top of the script says how), then upload them from `data/test_videos/multi/`.

To score search on the question sets in `evaluation/` from the command line, with nothing sent:

```bash
.venv/bin/python scripts/evaluate.py
```

## How it works

```text
upload -> audio (ffmpeg) -> transcript (Whisper) ----+
                                                     +-> search index (FAISS) -> matching excerpts -> model -> answer
          frames at scene changes -> descriptions ---+
```

A Flask page calls a FastAPI service. Video details are kept in SQLite (`data/catalogue.db`), and everything else in local
files under `data/`. Nothing reaches a model without passing the privacy gate. The design is in
[`docs/design/`](docs/design/README.md).

## Development

The rules for code, tests and commits are in [`AGENTS.md`](AGENTS.md), and the steps in
[`CONTRIBUTING.md`](CONTRIBUTING.md). Run the tests with `scripts/run_tests.sh`. Tests never call a model.

## License

[MIT](LICENSE)
