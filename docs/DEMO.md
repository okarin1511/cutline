# Demo

Setup once:

```
uv venv --python 3.12 .venv && uv pip install --python .venv -e '.[dev]'
.venv/bin/pytest -q
```

## CLI demo (phase 2)

```
.venv/bin/cutline-demo demo-out      # seeds the section 10 scenario
cd demo-out
C=../.venv/bin/cutline
$C log --graph                       # rough cut, 4 role branches merged with zero conflicts
$C branch                            # editor, sound, color, graphics, shorts-9x16, sponsor-cut, ...
$C diff main~4 main~3                # what the sound merge changed
$C switch sponsor-cut && $C since-approval   # 1 change since the sponsor approved v3
$C diff shorts-9x16 sponsor-cut      # deliverables diverge
$C switch main && $C merge sound-fix   # the conflict: editor and sound both changed verdict VO 2
$C resolve <conflict-id> --take theirs
$C export --format fcpxml -o merged.fcpxml   # import into the NLE as a new sequence
```

## Server (phase 3)

No Docker. One process, SQLite + a local object folder in ./server-data:

```
.venv/bin/cutline serve                      # http://127.0.0.1:8001, API docs at /docs
curl -X POST localhost:8001/demo/seed        # or seed from the app
# push/pull a local repo:
cd demo-out && ../.venv/bin/cutline push     # after setting "remote": "http://127.0.0.1:8001" in .cutline/config.json
```

Optional bucket: set it on the Settings page, or CUTLINE_S3_ENDPOINT / CUTLINE_S3_BUCKET / CUTLINE_S3_KEY / CUTLINE_S3_SECRET.
Auth: CUTLINE_TOKENS="jordan=tok1,priya=tok2" (unset = dev mode).

## Desktop app UI (phase 4)

```
.venv/bin/cutline serve                      # terminal 1
cd packages/desktop && npm i && npm run dev  # terminal 2, open http://localhost:5173
```

Click through, no terminal needed:
1. Empty state: "Load demo repository" (or Settings > Reset demo repository).
2. History: commit graph colored by role. Click "Merge sound into main" > Diff with parent: music bed swap and dialog gain badges.
3. Branch sponsor-cut: banner "Approved by sponsor ... 1 change since". Click it: the diff zooms to the shortened sponsor read.
4. Merge: sound-fix into main shows the verdict VO 2 conflict. Pick "Take sound-fix", Commit merge.
5. Review: proxy player with timecode, comment pins on the scrubber, replies, resolve, Approve this version.
6. Settings: server, your name, token, bucket settings with Test connection.

The proxy is one bars-and-timecode render shared by every commit until the phase 5 proxy pipeline.

## Real projects: import, render, export

1. In Final Cut: File > Export XML (.fcpxml or the default .fcpxmld bundle).
2. Drop it anywhere on the Cutline window (or Import from Final Cut in the sidebar). Pick the project and branch, Save version. Only the timeline is uploaded; clips are matched to the previous version automatically.
3. Review > Upload render: an H.264 export for reviewers. Later versions show it until they get their own. Served with byte ranges so Safari plays and seeks it.
4. On any version: Download for Final Cut (or Premiere XML, EDL). Import it as a new project next to the original.

## Sponsor review links (phase 5)

```
cd packages/desktop && npm run build   # the server serves this build at /review/<token>
.venv/bin/cutline serve
```

In the app, open a version > Review, type a reviewer name (for example dbrand), Create review link. The link is copied. The reviewer opens it in any browser with no login: they see that one version, the proxy, their own comment threads (team comments stay internal), and can approve or request changes. Their approval shows up in the team's approval banner like any other. Revoke with `DELETE /shares/<token>`.

Links point at the server the editor is connected to. For a sponsor outside your network that has to be the hosted server; set CUTLINE_PUBLIC_URL if it sits behind a proxy.

## Hosting on this Mac

```
scripts/host-on-this-mac.sh [ngrok-domain]   # start or restart: server on 8001 + ngrok tunnel, survives reboots
scripts/host-on-this-mac.sh token <name>     # add a teammate, prints their token
scripts/host-on-this-mac.sh stop
```

Real tokens are on (X-Cutline-User is ignored); put yours in the app under Settings > API token, and use `CUTLINE_TOKEN=...` for the CLI. Tokens: ~/.cutline/server.env. Logs: ~/.cutline/*.log. Data: ~/Library/Application Support/cutline-server. The Mac stays awake while plugged in. The server runs from this checkout, so switching git branches changes what it runs after a restart. Free ngrok shows reviewers a one-time warning page; without a claimed domain the address changes on every restart.

## Mac app

```
cd packages/desktop
npm run sidecar                    # PyInstaller builds the server into src-tauri/binaries
npm run tauri build -- --bundles app
open src-tauri/target/release/bundle/macos/Cutline.app
```

The app starts its own server on port 8001 with data in ~/Library/Application Support/app.cutline.desktop and stops it on quit (also on force quit). If `cutline serve` already holds 8001, the app uses that server instead. `npm run tauri dev` runs the app against the Vite dev server. Unsigned (ad-hoc only): on another Mac, open it once, then System Settings > Privacy & Security > Open Anyway. If macOS says it is "damaged", run `xattr -dr com.apple.quarantine /Applications/Cutline.app`.
