# Contributing to Cutline

Thanks for helping. Bug reports with a Final Cut export that shows the problem are the most useful thing you can send: strip anything private from it first, or describe the timeline if you cannot share it.

## Test Cutline in Final Cut

The most useful thing you can do if you have Final Cut Pro. Cutline's FCPXML passes Apple's DTDs and round trips 42 real exports in tests, but nobody has yet confirmed that Final Cut itself imports what Cutline writes. It takes about ten minutes and no media (expect missing media frames; only the edit structure is checked).

```sh
.venv/bin/python scripts/fcp_proof.py prepare ~/Desktop/cutline-proof
open -a "Final Cut Pro" ~/Desktop/cutline-proof/cutline-proof-*.fcpxml
```

1. Import each file into one new library (Final Cut asks where for each file).
2. Select that library in the sidebar, File > Export XML, save it in `~/Desktop/cutline-proof`.
3. Run `.venv/bin/python scripts/fcp_proof.py check ~/Desktop/cutline-proof ~/Desktop/cutline-proof/<exported file>`.
4. Post the output, your Final Cut version and macOS version in the "Final Cut import check" issue. If Final Cut rejects a file, paste its error and try the files in `single/` to find which project fails.

## Before you open a pull request

- Read [CLAUDE.md](CLAUDE.md): layout, commands and rules. They apply to people and coding agents alike.
- One concern per pull request. Every diff, merge or FCPXML mapping change comes with a test.
- Run `.venv/bin/pytest -q packages`, `.venv/bin/ruff check packages` and, for UI changes, `npm run build` in `packages/desktop`. To also check output against Apple's FCPXML DTDs, run `scripts/fetch-fcpxml-dtds.sh` and set `CUTLINE_FCPXML_DTD_DIR=packages/core/tests/fixtures/dtd`.
- Never commit secrets, footage or timelines you do not have the right to share.

## Licenses

The engine, CLI and demo (`packages/core`, `packages/cli`, `packages/demo`) are Apache 2.0. Everything else is AGPL 3.0. Your contribution is licensed under the license of the files it changes.

## Contributor agreement

Cutline is funded by a hosted service and may offer commercial licenses of the AGPL parts. To keep that possible, by submitting a contribution you agree that:

1. You wrote it, or otherwise have the right to submit it under these terms.
2. You grant the Cutline maintainers a perpetual, worldwide, non-exclusive, royalty-free, irrevocable license to use, copy, modify, distribute and sublicense your contribution, including under licenses other than the ones above.
3. You keep the copyright in your contribution and may use it however you like.

Say "I agree to the contributor agreement" in your first pull request.
