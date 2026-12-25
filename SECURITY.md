# Security

Visi-Agent is in early development. Only the latest commit on `main` receives fixes.

## Reporting a problem

Do not open a public issue. Use **Report a vulnerability** on the repository's Security tab on GitHub. Say what happens,
how to reproduce it and which commit you used. Do not include real videos, transcripts or keys.

## Known limits

Run it only on your own machine. Do not expose ports 8000 or 5000 to a network.

- **There is no login.** `REQUIRE_AUTH` and `RATE_LIMIT_ENABLED` currently have no effect (ISS-0007).
- **Transcripts, summaries and chat are readable** through the API by anyone who can reach it and knows or lists a video
  ID, because there is no login. The stored files themselves are no longer served (ISS-0008).
- **The default host is every network interface** unless `APP_HOST=127.0.0.1` is set (ISS-0009).
- **Uploads are barely checked** and have no size limit (ISS-0012).
- **Any frame of a video can be fetched** through the API the same way, to show what an answer relied on. **Look at the frames** sends frames of Full videos to the model.
- **Transcript text is sent to Google Gemini** for every summary and question. The per-video privacy setting is designed
  but not built ([D02](docs/design/d02-architecture.md)).

Details are in [`docs/design/ISSUES.md`](docs/design/ISSUES.md).

## Secrets

Keep keys in `.env.development`, which git ignores. If a key is ever committed or shared, replace it at once; removing it
from git history is not enough.
