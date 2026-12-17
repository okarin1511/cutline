"""Entry point for the server bundled inside the desktop app (built by scripts/build-sidecar.sh)."""

from __future__ import annotations

import os
import sys
import threading
import time


def _exit_with_app(pid: int) -> None:
    # The app may be force quit without killing us. Its pid is passed in because PyInstaller puts a bootloader
    # process between us. POSIX only: on Windows os.kill(pid, 0) would terminate the app.
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            os._exit(0)
        time.sleep(2)


def main() -> None:
    import uvicorn

    from cutline_server.app import app

    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8001
    if len(sys.argv) > 2 and os.name == "posix":
        threading.Thread(target=_exit_with_app, args=(int(sys.argv[2]),), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
