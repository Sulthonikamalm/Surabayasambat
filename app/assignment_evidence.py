"""Validate assignment photos and keep storage behind staff authorization."""

import io
import logging
import os
from pathlib import Path

import httpx
from fastapi import HTTPException
from PIL import Image, ImageOps

from app.config import get_settings

MAX_BYTES = 3_000_000
MAX_PIXELS = 24_000_000


def sanitize_photo(raw: bytes) -> bytes:
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Ukuran foto maksimal 3 MB.")
    try:
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as original:
            if original.width * original.height > MAX_PIXELS or getattr(original, "is_animated", False):
                raise HTTPException(422, "Gunakan foto tunggal dengan resolusi maksimal 24 megapiksel.")
            original.load()
            image = ImageOps.exif_transpose(original).convert("RGB")
            image.thumbnail((1920, 1920))
            image.info.clear()
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=85)
            return output.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "Gunakan foto JPG, PNG, atau WebP yang dapat dibuka.") from exc


class EvidenceStorage:
    def __init__(self, hosted: bool):
        self.hosted = hosted
        self.path = Path(get_settings().data_dir) / "private-assignments"
        self.origin = os.getenv("ASSIGNMENT_EVIDENCE_URL", "").rstrip("/")
        self.token = os.getenv("ASSIGNMENT_EVIDENCE_TOKEN", "")

    def exchange(self, method, key, content=None):
        if not self.origin or not self.token:
            raise HTTPException(503, "Penyimpanan foto belum siap.")
        try:
            response = httpx.request(method, self.origin, params={"key": key}, content=content, timeout=20,
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": "image/jpeg"})
            if response.status_code == 404 and method == "GET":
                raise HTTPException(404, "Foto tidak ditemukan.")
            response.raise_for_status()
            return response.content
        except httpx.HTTPError as exc:
            raise HTTPException(503, "Penyimpanan foto sedang tidak tersedia.") from exc

    def put(self, key, data):
        if self.hosted:
            self.exchange("PUT", key, data)
        else:
            try:
                self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
                with (self.path / key).open("xb") as target:
                    target.write(data)
            except OSError as exc:
                raise HTTPException(503, "Penyimpanan foto sedang tidak tersedia.") from exc

    def get(self, key):
        if self.hosted:
            return self.exchange("GET", key)
        try:
            return (self.path / key).read_bytes()
        except FileNotFoundError as exc:
            raise HTTPException(404, "Foto tidak ditemukan.") from exc
        except OSError as exc:
            raise HTTPException(503, "Penyimpanan foto sedang tidak tersedia.") from exc

    def discard(self, key):
        if not key:
            return
        try:
            if self.hosted:
                self.exchange("DELETE", key)
            else:
                (self.path / key).unlink(missing_ok=True)
        except (OSError, HTTPException):
            logging.getLogger(__name__).warning("Could not remove unlinked assignment photo %s", key)
