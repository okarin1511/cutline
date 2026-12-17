# CLAUDE.md

Guidance for Claude Code and other coding agents working in this repository. The same rules apply to human contributors. Start with [README.md](README.md); what to build next is in [docs/ROADMAP.md](docs/ROADMAP.md).

## Commands

```sh
uv venv --python 3.12 .venv && uv pip install --python .venv -e ".[dev]"   # setup
.venv/bin/pytest -q packages            # all Python tests
.venv/bin/ruff check packages           # lint
.venv/bin/cutline serve                 # server on 127.0.0.1:8001
cd packages/desktop && npm ci && npm run dev    # UI on localhost:5173
cd packages/desktop && npm run build            # type check and production build
cd packages/desktop && npm run sidecar && npm run tauri build   # Mac app
```

## Layout

| Path | What | May import |
|---|---|---|
| `packages/core` | Timeline model, diff, three way merge, clip identity, FCPXML, file conversion, local repository | stdlib, OpenTimelineIO |
| `packages/cli` | `cutline` command | core, httpx |
| `packages/server` | FastAPI app: sync, merge, comments, approvals, review links, renders | core, SQLAlchemy, boto3 |
| `packages/demo` | Synthetic demo project (`cutline-demo`) | core |
| `packages/desktop` | React UI and the Tauri Mac app shell | the server, over HTTP only |

## How it fits together

- A version is a content addressed commit pointing at a timeline object (normalized OTIO JSON) and a media manifest. Footage is never stored; clips reference media by content hash or by the NLE's asset id.
- Final Cut files go through `cutline_core.fcpxml`: the primary storyline becomes track `primary`, connected clips become `lane+N` / `lane-N` with anchors, and every element we do not model is carried through as raw XML. A merge must never drop a title, effect or keyframe.
- Clip identity across versions: `cutline.id` metadata, else the same media with the same source start, else the largest overlap.
- Merges run per clip and per domain (edit, color, gain, effects, speed, markers, metadata). A conflict only happens when both sides changed the same domain of the same clip.
- The desktop app never merges or parses timeline files itself; it calls the server. NLE panels will reuse the same React UI and API.

## Rules

- Python 3.12, type hints everywhere, ruff clean.
- `packages/core` stays pure: no web, database or UI imports.
- Every diff, merge or FCPXML mapping rule gets a test first. Fixtures live in `packages/core/tests/fixtures`.
- No Docker. The server is one process: SQLite and a local folder by default, another database or S3 compatible storage by env var.
- No secrets in the repo. Configuration comes from env vars (documented at the top of `packages/server/cutline_server/app.py`).
- UI text is plain and direct: no em dashes, no hype. Be honest about what happens: merges run in Cutline, and the editor imports the result as a new project.
- Small, focused changes; one concern per pull request.
- Record judgment calls in [docs/DECISIONS.md](docs/DECISIONS.md) and keep [docs/DEMO.md](docs/DEMO.md) runnable.
