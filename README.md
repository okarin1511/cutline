<p align="center">
  <img src="packages/desktop/src-tauri/icon.svg" width="88" alt="Cutline">
</p>

<h1 align="center">Cutline</h1>

<p align="center">
  <b>Version control for video edits.</b><br>
  Branch, diff, merge and approve timelines, the way software teams ship code.
</p>

<p align="center">
  <a href="https://github.com/okarin1511/cutline/actions/workflows/ci.yml"><img src="https://github.com/okarin1511/cutline/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/Final%20Cut%20Pro-early%20access-f59e0b" alt="Final Cut Pro: early access">
  <img src="https://img.shields.io/badge/python-3.12-3776ab" alt="Python 3.12">
  <img src="https://img.shields.io/badge/platform-macOS-18181b" alt="macOS">
  <a href="https://okarin1511.github.io/cutline-site/"><img src="https://img.shields.io/badge/website-cutline-60a5fa" alt="Website"></a>
</p>

<p align="center">
  <img src="docs/images/since.webp" alt="Cutline showing the one change since the sponsor approved: the sponsor read was trimmed by 1.5 seconds, highlighted on the timeline">
</p>

## Why

A video is never finished at handoff. Sound mixes to one cut, graphics animate to another, and the editor is already on a third. Today that means re-conforming by hand, re-watching whole videos to find what moved, and file names like `Review_v12_FINAL_final2`.

Cutline treats the timeline as the source of truth. Every department works on its own branch. Cutline understands clips, lanes, trims, grades and gain, so it merges the work instead of picking a winner, and it can tell a sponsor exactly what changed since they approved.

## How it works

| | |
|---|---|
| **Save a version** | Export XML from Final Cut and drop it on Cutline. Only the timeline is uploaded: a few hundred KB per version. Footage stays on your storage. |
| **Branch** | Edit, sound, color and graphics each get a branch of the same timeline, so nobody waits for anyone. |
| **Diff** | Every version shows what changed, clip by clip: trims, moves, swaps, regrades and gain changes, on the timeline. |
| **Merge** | Clip level, ripple aware merges. Trims shift everything after them, connected titles and music stay attached. A conflict only appears when two people changed the same clip, and you pick a side. |
| **Approve** | Send a review link for the exact version. Sponsors watch, comment at the frame and approve with no login. The next version shows only what changed since. |
| **Back to your editor** | Download any version as FCPXML (or Premiere XML, EDL) and import it as a new project next to the original. |

<table>
  <tr>
    <td width="50%"><img src="docs/images/merge.webp" alt="Merge view with one conflict and the options Keep main and Take sound-fix"></td>
    <td width="50%"><img src="docs/images/review.webp" alt="Sponsor review page with video, timeline, a comment and Approve this version"></td>
  </tr>
  <tr>
    <td align="center"><sub>Merges ask only about the clip both sides touched</sub></td>
    <td align="center"><sub>Sponsors review the exact cut from a link</sub></td>
  </tr>
</table>

## Architecture

```mermaid
flowchart LR
  FCP["Final Cut Pro<br/>(Premiere, Resolve later)"] -- "FCPXML export" --> App
  App["Cutline app<br/>React + Tauri"] <-- "HTTP API" --> Server["Cutline server<br/>FastAPI"]
  CLI["cutline CLI"] <-- "push / pull" --> Server
  Server --> Core["Engine<br/>timeline, diff, merge, FCPXML"]
  Server --> Store[("Versions<br/>SQLite + folder or S3")]
  Reviewer["Sponsor<br/>any browser"] -- "review link" --> Server
  App -- "download FCPXML" --> FCP
  NAS[("Your NAS / SAN<br/>original footage")] -. "referenced by hash, never uploaded" .- Core
```

- **Engine** (`packages/core`): a typed timeline model, clip identity across versions, a per clip and per domain three way merge (also inside secondary storylines, compound clips and multicam angles), and native FCPXML read and write that carries every element it does not model through untouched, so titles, effects, keyframes and roles survive a merge.
- **Server** (`packages/server`): one process. Content addressed versions, branches, merges, threaded comments anchored to clips, approvals, review links and renders. SQLite and a local folder by default; an S3 compatible bucket (beta) for teams.
- **App** (`packages/desktop`): the review and merge UI, as a web app and as a Mac app with the server bundled inside.
- **CLI** (`packages/cli`): `cutline init / snap / diff / merge / push / pull / export` for scripted and offline work.

## Status

Cutline is in early access with Final Cut Pro teams.

| | |
|---|---|
| Final Cut Pro (FCPXML 1.8 to 1.15, `.fcpxmld` bundles) | Working. Tested on 42 real exports and validated against Apple's DTDs; import check in Final Cut itself still needed: [help test it](CONTRIBUTING.md#test-cutline-in-final-cut) |
| Premiere Pro XML, EDL, OTIO export | Working |
| Mac app | Working, unsigned builds |
| Panel inside Final Cut | Next |
| Native Premiere Pro and DaVinci Resolve | Planned |

See [docs/ROADMAP.md](docs/ROADMAP.md).

## Quick start

Requires Python 3.12, [uv](https://docs.astral.sh/uv/), Node 20+ and, for the Mac app, Rust.

```sh
git clone https://github.com/okarin1511/cutline.git && cd cutline
uv venv --python 3.12 .venv && uv pip install --python .venv -e ".[dev]"

.venv/bin/cutline serve                          # server on http://127.0.0.1:8001
cd packages/desktop && npm ci && npm run dev     # app on http://localhost:5173
```

Open the app and choose **Load demo repository**: a 12 minute review with editor, sound, color, graphics and sponsor branches. Or drop your own FCPXML export on the window.

More: [docs/DEMO.md](docs/DEMO.md) (full walkthrough, CLI, hosting, Mac app build) and [CLAUDE.md](CLAUDE.md) (layout, rules, commands for contributors and coding agents).

## Development

```sh
.venv/bin/pytest -q packages      # Python tests
.venv/bin/ruff check packages     # lint
cd packages/desktop && npm run build
```

Design decisions and their reasons are in [docs/DECISIONS.md](docs/DECISIONS.md).

## Pricing

Cutline is open source. Run it yourself for free, solo or with your team. Hosted Cutline (sync, review links for sponsors, renders and logins, with nothing to run) will be a paid plan per editor; reviewers are always free. Early studios get it free in exchange for feedback: [get in touch](mailto:aseem.khandekar@gmail.com).

## Contributing

Issues and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first; [CLAUDE.md](CLAUDE.md) has the layout, commands and rules.

## License

- Engine, CLI and demo (`packages/core`, `packages/cli`, `packages/demo`): [Apache 2.0](packages/core/LICENSE)
- Everything else, including the server and app: [AGPL 3.0](LICENSE)
