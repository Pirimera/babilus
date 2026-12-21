"""Celebrity index tests."""

import json

import cv2
import numpy as np
from src.celebrity_index import load_index, match_face_crop
from src.embedding import compute_embedding


def test_match_face_crop_with_index(tmp_path, monkeypatch) -> None:
    image = np.zeros((120, 120, 3), dtype=np.uint8)
    cv2.rectangle(image, (30, 30), (90, 90), (220, 180, 160), thickness=-1)
    crop = image[30:90, 30:90]
    embedding = compute_embedding(crop).astype(float).tolist()

    index_dir = tmp_path / "tr-celebrity-index"
    index_dir.mkdir(parents=True)
    (index_dir / "index.json").write_text(
        json.dumps(
            {
                "version": 1,
                "entries": [
                    {
                        "id": "sample-person",
                        "name": "Sample Person",
                        "embeddings": [embedding],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setenv("FACE_DATA_DIR", str(tmp_path))
    load_index(force=True)

    match = match_face_crop(crop)
    assert match is not None
    assert match["id"] == "sample-person"
    assert match["name"] == "Sample Person"
