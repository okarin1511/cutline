# Cutline app

The Cutline UI (React, TypeScript, Vite, Tailwind) and the Tauri shell that packages it as a Mac app with the Cutline server bundled inside.

```sh
npm ci
npm run dev        # browser, against a server at http://127.0.0.1:8001 (Settings to change)
npm run build      # type check and production build into dist/
npm run sidecar    # build the bundled server binary (PyInstaller)
npm run tauri build -- --bundles app,dmg   # Mac app and disk image
```

| File | |
|---|---|
| `src/App.tsx` | Shell, history graph, diff page, approvals |
| `src/Lanes.tsx` | Diff lanes: before and after rows per track |
| `src/Merge.tsx` | Merge preview and conflict picker |
| `src/Review.tsx` | Review player, comments, review links; also the sponsor page at `/review/<token>` |
| `src/Import.tsx` | FCPXML import (files and `.fcpxmld` bundles) |
| `src-tauri/` | Mac app shell; starts the bundled server and stops it on quit |
