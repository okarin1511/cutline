#!/bin/sh
# Builds the Python server into one binary that Tauri ships as a sidecar.
set -e
cd "$(dirname "$0")/.."
TRIPLE=$(rustc -vV | sed -n 's/^host: //p')
OUT=packages/desktop/src-tauri/binaries
.venv/bin/pyinstaller --onefile --noconfirm --clean --log-level WARN \
  --name "cutline-server-$TRIPLE" --distpath "$OUT" \
  --workpath build/pyinstaller --specpath build/pyinstaller \
  --collect-all opentimelineio --collect-all otio_fcpx_xml_adapter \
  --collect-all otio_fcp_adapter --collect-all otio_cmx3600_adapter \
  --copy-metadata otio_fcpx_xml_adapter --copy-metadata otio_fcp_adapter --copy-metadata otio_cmx3600_adapter \
  packages/server/cutline_server/sidecar.py
echo "built $OUT/cutline-server-$TRIPLE"
