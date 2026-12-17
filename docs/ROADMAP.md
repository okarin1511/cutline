# Roadmap

## Goal

A tool a creator studio runs on a real video: edit, sound, color and graphics work on branches, merge at the timeline level, and sponsors approve exact versions. Final Cut Pro first, Premiere and Resolve after. Mac app first, cross platform by design.

## Where we are (December 2026)

Working end to end: diff, three way merge and clip identity; native FCPXML read and write with pass-through, including merges inside secondary storylines, compound clips and multicam angles; CLI; server (SQLite or Postgres, local folder or S3 compatible bucket); desktop app (history, diff lanes, merge, review, approvals, settings) as a browser app and an unsigned Mac app with the server bundled; FCPXML import and export from the app; review renders; sponsor review links; hosting from a Mac through ngrok.

Tested on 42 real Final Cut exports (FCPXML 1.8 to 1.15) with output validated against Apple's DTDs in CI. Biggest open risk: no import into a real Final Cut install yet. The check is ready (`scripts/fcp_proof.py`) and needs Final Cut.

## Next, in order

1. **Prove it in Final Cut.** Install Final Cut (the Apple Creator Studio free trial on the App Store), run `scripts/fcp_proof.py prepare`, import the files, export the library, run `check`. Then one real project end to end: two branches (trim, regrade, music swap), merge, download, import, watch it. Fix whatever Final Cut disagrees with.
2. **Close the review loop inside Final Cut.** Sponsor and team comments come back as markers on the downloaded project, at the right frame, so the editor works through notes in their own timeline. Renders go to review straight from Final Cut (a Share destination or a Compressor watch folder) instead of a manual upload.
3. **Pilot readiness.** Signed and notarized Mac app (Apple Developer account), a permanent address (ngrok static domain now, a small cloud host when the Mac being asleep hurts), email logins with per project access instead of shared tokens, sampled hashing for large NAS media.
4. **Final Cut Workflow Extension.** A panel inside Final Cut showing the same React UI: drag a project in to save a version, click a change to jump the playhead, open merged results without leaving Final Cut.
5. **Premiere Pro.** A UXP panel reusing the React UI, with native Premiere project read and write (today Premiere gets XML and EDL exports only). DaVinci Resolve after, through its scripting API.

Do not polish a later step before the earlier one works.
