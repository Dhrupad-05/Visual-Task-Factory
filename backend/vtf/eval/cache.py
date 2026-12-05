"""Disk cache keyed by model, prompt, and image content."""

import hashlib
import json
from pathlib import Path


class DiskCache:
    """Small JSON disk cache that prevents duplicate model calls."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def key(model_name: str, prompt: str, image_path: Path) -> str:
        """Build a stable cache key from request identity and image bytes."""

        image_hash = hashlib.sha256(image_path.read_bytes()).hexdigest()
        payload = f"{model_name}\0{prompt}\0{image_hash}".encode()
        return hashlib.sha256(payload).hexdigest()

    def get_record(self, model_name: str, prompt: str, image_path: Path) -> dict[str, object] | None:
        """Return a cached response record, upgrading legacy text-only entries."""

        path = self.root / f"{self.key(model_name, prompt, image_path)}.json"
        if not path.exists():
            return None
        record = json.loads(path.read_text(encoding="utf-8"))
        if "raw_text" not in record:
            raise ValueError(f"invalid cache record: {path.name}")
        return record

    def get(self, model_name: str, prompt: str, image_path: Path) -> str | None:
        """Return cached raw text or ``None`` on a cache miss."""

        record = self.get_record(model_name, prompt, image_path)
        return str(record["raw_text"]) if record is not None else None

    def put_record(self, model_name: str, prompt: str, image_path: Path, record: dict[str, object]) -> None:
        """Persist response text and optional structured provider metadata."""

        path = self.root / f"{self.key(model_name, prompt, image_path)}.json"
        if not isinstance(record.get("raw_text"), str):
            raise ValueError("cache records require raw_text")
        path.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")

    def put(self, model_name: str, prompt: str, image_path: Path, raw_text: str) -> None:
        """Persist a legacy text-only cache entry."""

        self.put_record(model_name, prompt, image_path, {"raw_text": raw_text})
