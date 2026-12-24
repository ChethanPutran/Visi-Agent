# Design documents: Visi-Agent

What Visi-Agent does today, what it should become, and why. This folder is the design record: change it in the same
branch as the code it describes. It was split on 2026-12-24 from the "Visi-Agent design document" page.

| # | Document | Covers |
|---|---|---|
| 01 | [Audit of the current system](01-audit.md) | What works and what does not |
| D01 | [Requirements and scope](d01-requirements.md) | R1 to R20, with the release of each |
| D02 | [Architecture](d02-architecture.md) | Paths, catalogue, outbound gate, privacy policy |
| D03 | [Duplicates, partial re-indexing and versions](d03-duplicates-and-versions.md) | R5, R6, R7 |
| D04 | [Questions and answers](d04-questions-and-answers.md) | R8, R16, R17, answer limits |
| D05 | [Visual and sound content](d05-visual-and-sound.md) | R9, R10, R11, R13 |
| D06 | [Private face matching and entity memory](d06-people-and-entities.md) | R18, R19 |
| D07 | [Live video, motion and live work assistant](d07-live-and-motion.md) | R12, R14, R15, R20 (future work) |
| D08 | [Security, quality, cost and reliability](d08-security-and-quality.md) | Cross-cutting gaps |
| D09 | [Roadmap and open questions](d09-roadmap.md) | Order of work, open topics |
| - | [Issues](ISSUES.md) | Bugs, gaps and debt (`ISS-NNNN`) |

Planned work that is not a defect is in [`TODO.md`](../../TODO.md).

**Rules**
- Requirement IDs are never reused or removed. Work that does not fit this project is marked Future work.
- When a feature is built, update its document, the status in [D01](d01-requirements.md) and the [audit](01-audit.md).
- A new document starts with a `Purpose:` line and a `Status:` line, and gets a row in the table above.
- Older notes in `doc/` describe earlier ideas (MCP server, Pinecone, streaming platform). They are not the design.
