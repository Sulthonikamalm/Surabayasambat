"""Single development entry point with a clear duplicate-server diagnostic."""

import json
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

import uvicorn

from app.config import get_settings


PAPER_SCOPE = "plug-and-play civic issue intelligence"
API_CONTRACT = "unified-dashboard-v2"


def port_is_available(host: str, port: int) -> bool:
    """Probe the bind address before Uvicorn starts its application lifecycle."""
    bind_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    family = socket.AF_INET6 if ":" in bind_host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as probe:
        if sys.platform == "win32":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind((bind_host, port))
        except OSError:
            return False
    return True


def existing_service_metadata(host: str, port: int) -> dict:
    check_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    try:
        with urllib.request.urlopen(f"http://{check_host}:{port}/api/health", timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, ValueError, urllib.error.URLError):
        return {}


def existing_service_is_surabayasambat(host: str, port: int) -> bool:
    """Accept only a running server with the current frontend/API contract."""
    payload = existing_service_metadata(host, port)
    return payload.get("paper_scope") == PAPER_SCOPE and payload.get("api_contract") == API_CONTRACT


if __name__ == "__main__":
    settings = get_settings()
    if not port_is_available(settings.app_host, settings.app_port):
        url = f"http://127.0.0.1:{settings.app_port}"
        metadata = existing_service_metadata(settings.app_host, settings.app_port)
        if metadata.get("paper_scope") == PAPER_SCOPE and metadata.get("api_contract") == API_CONTRACT:
            print(f"SurabayaSambat sudah berjalan di {url}")
            print("Buka alamat tersebut di browser; tidak perlu menjalankan python run.py lagi.")
            raise SystemExit(0)
        if metadata.get("paper_scope") == PAPER_SCOPE:
            print(f"ERROR: SurabayaSambat versi lama masih berjalan di {url}.", file=sys.stderr)
            print("Hentikan proses lama pada port tersebut, lalu jalankan python run.py kembali.", file=sys.stderr)
            raise SystemExit(1)
        print(f"ERROR: port {settings.app_port} sedang dipakai proses lain.", file=sys.stderr)
        print("Hentikan proses tersebut atau ubah APP_PORT di file .env, misalnya APP_PORT=8001.", file=sys.stderr)
        raise SystemExit(1)
    if os.getenv("SURABAYASAMBAT_OPEN_BROWSER", "").strip().lower() in {"1", "true", "yes"}:
        def _open_when_ready() -> None:
            url = f"http://127.0.0.1:{settings.app_port}"
            for _ in range(40):
                time.sleep(0.5)
                if existing_service_is_surabayasambat(settings.app_host, settings.app_port):
                    webbrowser.open(url)
                    return

        threading.Thread(target=_open_when_ready, daemon=True).start()
    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=False,
    )
