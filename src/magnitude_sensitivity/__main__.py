"""Start the tool:  python -m magnitude_sensitivity

Standalone, a browser page opens on this computer. A portal starts the same
program with --hosted and proxies requests to it.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import argparse
import os
import socket
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path

DEFAULT_PORT = 8765
SECRET_ENV = "MAGSENS_SECRET"


def _free_port(host, first, tries=10):
    for port in range(first, first + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind((host, port))
                return port
            except OSError:
                continue
    raise OSError(f"No free port from {first} to {first + tries - 1}.")


def _exit_with_parent(pid):
    """Stop this program when the process that started it ends."""

    def wait():
        if os.name == "nt":
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
            kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            handle = kernel32.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
            if not handle:
                if ctypes.get_last_error() != 87:  # 87: no such process
                    sys.stderr.write(f"Cannot watch process {pid}; continuing without it.\n")
                    return
            else:
                kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
        else:
            import time

            while True:
                try:
                    os.kill(int(pid), 0)
                except OSError:
                    break
                time.sleep(2.0)
        os._exit(0)

    threading.Thread(target=wait, daemon=True).start()


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="magnitude_sensitivity",
        description="Magnitude sensitivity: deterministic maps and probabilistic array design.",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=None,
                        help=f"Port to listen on. Default: the first free port from {DEFAULT_PORT}.")
    parser.add_argument("--data-dir", default=None,
                        help="Folder for stored runs. Default: a folder in the temporary directory.")
    parser.add_argument("--no-browser", action="store_true", help="Do not open a browser page.")
    parser.add_argument("--hosted", action="store_true",
                        help=f"Run behind a portal: every request must carry the secret in {SECRET_ENV}.")
    parser.add_argument("--parent-pid", type=int, default=None,
                        help="Stop when this process ends.")
    args = parser.parse_args(argv)

    import uvicorn

    from .api.app import create_app

    secret = None
    if args.hosted:
        secret = os.environ.get(SECRET_ENV, "")
        if not secret:
            parser.error(f"--hosted needs the {SECRET_ENV} environment variable.")
    if args.parent_pid:
        _exit_with_parent(args.parent_pid)

    data_dir = Path(args.data_dir) if args.data_dir else Path(tempfile.gettempdir()) / "magnitude_sensitivity"
    data_dir.mkdir(parents=True, exist_ok=True)
    port = args.port if args.port is not None else _free_port(args.host, DEFAULT_PORT)
    app = create_app(data_dir, secret=secret)
    url = f"http://{args.host}:{port}/"
    sys.stdout.write("Magnitude sensitivity: " + url + "\n")
    if not args.hosted:
        sys.stdout.write("Leave this window running. Press Ctrl+C to stop.\n")
    sys.stdout.flush()
    if not args.hosted and not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=args.host, port=port, log_level="warning" if args.hosted else "info")


if __name__ == "__main__":
    main()
