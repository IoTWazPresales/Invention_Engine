#!/usr/bin/env python3
import os
import shutil
import signal
import socket
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "apps" / "api"
WEB_DIR = ROOT / "apps" / "web"


def find_free_port(start: int) -> int:
    p = start
    while p < start + 50:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
        p += 1
    raise RuntimeError(f"No free port found in range {start}-{start+49}")


def main():
    py = shutil.which("python3") or shutil.which("python")
    if not py:
        raise RuntimeError("Python executable not found")

    api_start = int(os.getenv("DISCOVERY_API_PORT", "8010"))
    web_start = int(os.getenv("DISCOVERY_WEB_PORT", "3010"))
    api_port = find_free_port(api_start)
    web_port = find_free_port(web_start)

    print(f"[Discovery OS] API port: {api_port}")
    print(f"[Discovery OS] WEB port: {web_port}")
    print(f"[Discovery OS] API docs: http://127.0.0.1:{api_port}/docs")
    print(f"[Discovery OS] Web app:  http://127.0.0.1:{web_port}")

    api_env = os.environ.copy()
    web_env = os.environ.copy()
    web_env["NEXT_PUBLIC_API_BASE"] = f"http://127.0.0.1:{api_port}"

    api_cmd = [py, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port), "--reload"]
    web_cmd = ["npm", "run", "dev", "--", "--port", str(web_port)]

    api_proc = subprocess.Popen(api_cmd, cwd=API_DIR, env=api_env)
    web_proc = subprocess.Popen(web_cmd, cwd=WEB_DIR, env=web_env)

    def shutdown(*_args):
        for proc in (api_proc, web_proc):
            if proc.poll() is None:
                proc.terminate()
        for proc in (api_proc, web_proc):
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    while True:
        if api_proc.poll() is not None:
            shutdown()
        if web_proc.poll() is not None:
            shutdown()
        signal.pause()


if __name__ == "__main__":
    main()
