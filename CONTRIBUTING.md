# Contributing

The rules for code, tests and commits are in [`AGENTS.md`](AGENTS.md). They apply to people and AI agents alike.

## Setup

You need Python 3.11, `ffmpeg` and a Gemini API key for summaries and answers.

```bash
git clone https://github.com/ChethanPutran/Visi-Agent.git
cd Visi-Agent
python3.11 -m venv .venv
.venv/bin/pip install ".[test]"
git config core.hooksPath .githooks && git config commit.template .gitmessage
```

The dependency list is incomplete, so a clean install does not run yet (ISS-0020). Put your settings, including
`GEMINI_API_KEY`, in `.env.development`. Never commit that file.

## Making a change

1. Pick an item from [`TODO.md`](TODO.md) or [`docs/design/ISSUES.md`](docs/design/ISSUES.md), or add one.
2. Branch from `main`: `git checkout -b fix/<short-name>`.
3. Write a test that fails, then make the change. Tests must not call Gemini or touch `data/`.
4. Run the working tests (the command is in section 2 of [`AGENTS.md`](AGENTS.md)) and your new tests. The page tests need
   Chrome or Chromium and are skipped without it.
5. Update the issue row, the design document and `TODO.md`.
6. Commit as described in [section 8 of `AGENTS.md`](AGENTS.md#8-git-and-commit-messages).
7. Open a pull request, fill in the template, and use the commit format for its title.

Report security problems privately, as described in [`SECURITY.md`](SECURITY.md).
