#!/usr/bin/env python3
"""
Zero-dependency local HTTP server and desktop launcher for Biblical World Atlas.
Works both directly from a source checkout and when installed as a .deb package
under /usr/share/biblical-world-atlas.
"""

import argparse
import functools
import http.server
import json
import mimetypes
import os
import pathlib
import signal
import socket
import subprocess
import sys
import threading
import urllib.request
import webbrowser

VERSION = "1.0.0"
DEFAULT_PORT = 8090
SIGNATURE = "Biblical World Atlas"

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/json", ".geojson")
mimetypes.add_type("application/json", ".json")


def detect_root() -> pathlib.Path:
    here = pathlib.Path(__file__).resolve().parent
    if (here / "index.html").is_file():
        return here
    system_dir = pathlib.Path("/usr/share/biblical-world-atlas")
    if (system_dir / "index.html").is_file():
        return system_dir
    return here


def state_file() -> pathlib.Path:
    base = pathlib.Path(os.environ.get("XDG_CACHE_HOME", pathlib.Path.home() / ".cache"))
    d = base / "biblical-world-atlas"
    d.mkdir(parents=True, exist_ok=True)
    return d / "server.json"


def is_atlas_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=0.6) as resp:
            if resp.status != 200:
                return False
            chunk = resp.read(2048).decode("utf-8", errors="ignore")
            return SIGNATURE in chunk
    except Exception:
        return False


def open_url(url: str) -> None:
    try:
        subprocess.Popen(
            ["xdg-open", url],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        webbrowser.open(url)


def stop_existing() -> int:
    sf = state_file()
    if not sf.exists():
        print("No running Biblical World Atlas instance found.")
        return 0
    try:
        info = json.loads(sf.read_text(encoding="utf-8"))
        pid = int(info.get("pid", 0))
        if pid > 0:
            os.kill(pid, signal.SIGTERM)
            print(f"Stopped Biblical World Atlas server (PID {pid}).")
    except ProcessLookupError:
        print("Server process was already stopped.")
    except Exception as exc:
        print(f"Could not stop server: {exc}", file=sys.stderr)
        return 1
    finally:
        sf.unlink(missing_ok=True)
    return 0


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def find_free_port(preferred: int) -> int:
    for port in (preferred, preferred + 1, preferred + 2, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    return preferred


def main() -> int:
    parser = argparse.ArgumentParser(description="Biblical World Atlas launcher & local server")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Port to listen on (default: {DEFAULT_PORT})")
    parser.add_argument("--root", type=pathlib.Path, default=None, help="Override static web root directory")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    parser.add_argument("--stop", action="store_true", help="Stop an existing background server")
    parser.add_argument("--version", action="version", version=f"biblical-world-atlas {VERSION}")
    args = parser.parse_args()

    if args.stop:
        return stop_existing()

    root = (args.root or detect_root()).resolve()
    if not (root / "index.html").is_file():
        print(f"Error: index.html not found in {root}", file=sys.stderr)
        return 1

    # Reuse already-running instance cleanly when launched from desktop menu
    sf = state_file()
    if sf.exists() and not args.no_browser:
        try:
            info = json.loads(sf.read_text(encoding="utf-8"))
            existing_port = int(info.get("port", 0))
            if existing_port and is_atlas_running(existing_port):
                url = f"http://127.0.0.1:{existing_port}/"
                print(f"Biblical World Atlas is already running at {url}")
                open_url(url)
                return 0
        except Exception:
            pass

    port = find_free_port(args.port)
    handler = functools.partial(QuietHandler, directory=str(root))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    url = f"http://127.0.0.1:{port}/"

    try:
        sf.write_text(json.dumps({"pid": os.getpid(), "port": port, "url": url}), encoding="utf-8")
    except OSError:
        pass

    def _cleanup(*_args):
        sf.unlink(missing_ok=True)
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _cleanup)

    print(f"Biblical World Atlas v{VERSION} running at {url}")
    print(f"Serving files from {root}")
    print("Press Ctrl+C (or run `biblical-world-atlas --stop`) to stop.")

    if not args.no_browser:
        threading.Timer(0.45, lambda: open_url(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        sf.unlink(missing_ok=True)
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
