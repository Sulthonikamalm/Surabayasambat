"""Windows-friendly preflight for the single SurabayaSambat runtime."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request


PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _models() -> list[str] | None:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/v1/models", timeout=3) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return [str(item.get("id")) for item in payload.get("data", []) if isinstance(item, dict)]
    except (OSError, ValueError, urllib.error.URLError):
        return None


def _ollama_executable() -> str | None:
    found = shutil.which("ollama")
    if found:
        return found
    local = os.getenv("LOCALAPPDATA")
    candidate = Path(local or "") / "Programs" / "Ollama" / "ollama.exe"
    return str(candidate) if candidate.is_file() else None


def _start_ollama(executable: str) -> bool:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        subprocess.Popen(
            [executable, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
    except OSError:
        return False
    for _ in range(12):
        time.sleep(1)
        if _models() is not None:
            return True
    return False


def main() -> int:
    print("\n[1/4] Memeriksa Python dan dependency...")
    if not ((3, 11) <= sys.version_info[:2] < (3, 13)):
        print(f"ERROR: Gunakan Python 3.11 atau 3.12. Versi aktif: {sys.version.split()[0]}")
        return 1
    try:
        import argon2  # noqa: F401
        import fastapi  # noqa: F401
        import sqlalchemy  # noqa: F401
        import uvicorn  # noqa: F401
        from app.config import get_settings
        from app.database.migrate import upgrade_database
        from app.database import session as db_session
        from sqlalchemy import text
    except ImportError as exc:
        print(f"ERROR: Dependency belum lengkap ({exc.name}).")
        print('Jalankan: python -m pip install -e ".[test]"')
        return 1
    print(f"OK: Python {sys.version.split()[0]}")

    print("[2/4] Memeriksa database...")
    try:
        settings = get_settings()
        settings.ensure_directories()
        db_session.configure_database(settings)
        upgrade_database(settings)
        with db_session.engine.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()
        print("OK: database siap dan migrasi sudah terbaru.")
    except Exception as exc:
        print(f"ERROR: database tidak siap ({type(exc).__name__}: {exc})")
        return 1

    print("[3/4] Memeriksa Ollama dan Sahabat-AI...")
    models = _models()
    executable = _ollama_executable()
    if models is None and executable:
        print("Ollama terpasang tetapi belum aktif; mencoba menyalakannya...")
        if _start_ollama(executable):
            models = _models()
    if models is None:
        print("PERINGATAN: Ollama tidak tersambung. Aplikasi tetap berjalan; analisis AI akan dijeda/fallback.")
    elif settings.llm_model_id not in models:
        print(f"PERINGATAN: model {settings.llm_model_id} belum tersedia. Aplikasi tetap berjalan.")
        print(f"Pasang nanti dengan: ollama pull {settings.llm_model_id}")
    else:
        print(f"OK: Sahabat-AI siap ({settings.llm_model_id}).")

    print("[4/4] Memeriksa koneksi pengambilan data...")
    if settings.apify_tokens:
        print(f"OK: {len(settings.apify_tokens)} koneksi Apify dikonfigurasi.")
    else:
        print("PERINGATAN: APIFY_TOKEN belum diisi. Dashboard dan AI tetap dapat dipakai, tetapi pengambilan data baru belum dapat dimulai.")
    print("\nPemeriksaan selesai. Menjalankan satu aplikasi SurabayaSambat...\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
