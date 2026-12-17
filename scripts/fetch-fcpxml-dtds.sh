#!/bin/sh
# Downloads Apple's FCPXML DTDs (1.8 to 1.15) for the DTD validation tests.
# The DTDs are Apple's ("All rights reserved"), so they are not committed; they land in a gitignored folder.
# Run the tests with: CUTLINE_FCPXML_DTD_DIR=packages/core/tests/fixtures/dtd .venv/bin/pytest -q packages
# Final Cut Pro also ships these DTDs inside its app bundle; point CUTLINE_FCPXML_DTD_DIR there if you prefer.
set -e
cd "$(dirname "$0")/.."
OUT=packages/core/tests/fixtures/dtd
mkdir -p "$OUT"
CP=https://raw.githubusercontent.com/CommandPost/CommandPost/9fac6d6445811974711022437c78e46fa86d4871/src/extensions/cp/apple/fcpxml/dtd
OK=https://raw.githubusercontent.com/TheAcharya/OpenFCPXMLKit/1e4b53422c1402061329f46bfa5e0c26aec10eca/Sources/OpenFCPXMLKit/FCPXML%20DTDs
for v in 1_8 1_9 1_10 1_11 1_12 1_13 1_14; do
  curl -sSf -o "$OUT/FCPXMLv$v.dtd" "$CP/FCPXMLv$v.dtd"
done
curl -sSf -o "$OUT/FCPXMLv1_15.dtd" "$OK/Final_Cut_Pro_XML_DTD_version_1.15.dtd"
echo "DTDs in $OUT"
