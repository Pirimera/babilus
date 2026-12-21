#!/usr/bin/env python3
"""Build TR celebrity face index from curated source images.

Source layout (under --source, default data/face/tr-public-figures):

    <celebrity-id>/
      meta.json          # optional: {"id": "...", "name": "Display Name"}
      *.jpg / *.png

Writes data/face/tr-celebrity-index/index.json for face-service.

Requires OpenCV (same as face worker): pip install opencv-python-headless numpy
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
FACE_SRC = REPO_ROOT / "workers" / "face"
sys.path.insert(0, str(FACE_SRC))

from src.celebrity_index import detect_largest_face  # noqa: E402
from src.embedding import compute_embedding  # noqa: E402

DEFAULT_DATA = REPO_ROOT / "data" / "face"
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def _read_meta(folder: Path) -> tuple[str, str]:
    meta_path = folder / "meta.json"
    celebrity_id = folder.name
    display_name = celebrity_id.replace("-", " ").title()
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if isinstance(meta.get("id"), str) and meta["id"].strip():
            celebrity_id = meta["id"].strip()
        if isinstance(meta.get("name"), str) and meta["name"].strip():
            display_name = meta["name"].strip()
    return celebrity_id, display_name


def _embed_image(path: Path) -> list[float] | None:
    raw = path.read_bytes()
    array = np.frombuffer(raw, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        print(f"  skip unreadable image: {path}")
        return None

    crop = detect_largest_face(image)
    if crop is None:
        print(f"  skip (no face): {path}")
        return None

    embedding = compute_embedding(crop)
    return embedding.astype(float).tolist()


def build_index(source: Path, index_dir: Path) -> dict[str, object]:
    entries: list[dict[str, object]] = []
    if not source.is_dir():
        raise FileNotFoundError(f"Source directory not found: {source}")

    for folder in sorted(source.iterdir()):
        if not folder.is_dir():
            continue

        celebrity_id, display_name = _read_meta(folder)
        embeddings: list[list[float]] = []
        for image_path in sorted(folder.iterdir()):
            if image_path.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            vector = _embed_image(image_path)
            if vector is not None:
                embeddings.append(vector)

        if not embeddings:
            print(f"skip {folder.name}: no usable face embeddings")
            continue

        entries.append({"id": celebrity_id, "name": display_name, "embeddings": embeddings})
        print(f"indexed {display_name}: {len(embeddings)} embedding(s)")

    return {"version": 1, "engine": "opencv-histogram-f1", "entries": entries}


def main() -> int:
    parser = argparse.ArgumentParser(description="Build TR celebrity face index")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--source", type=Path, default=None)
    args = parser.parse_args()

    data_dir = args.data_dir
    source = args.source or (data_dir / "tr-public-figures")
    index_dir = data_dir / "tr-celebrity-index"
    index_dir.mkdir(parents=True, exist_ok=True)

    try:
        index = build_index(source, index_dir)
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 1

    output = index_dir / "index.json"
    output.write_text(json.dumps(index, indent=2), encoding="utf-8")
    print(f"Wrote {len(index['entries'])} celebrities → {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
