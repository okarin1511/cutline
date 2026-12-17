# Contributing to Cutline

Thanks for helping. Bug reports with a Final Cut export that shows the problem are the most useful thing you can send: strip anything private from it first, or describe the timeline if you cannot share it.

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
