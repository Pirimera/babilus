"""Celebrity index tests."""

import json

import numpy as np
import pytest
from src import celebrity_index
from src.celebrity_index import ENGINE, has_entries, load_index, match_embedding


def vector(*values: float) -> np.ndarray:
    result = np.zeros(128, dtype=np.float32)
    result[: len(values)] = values
    return result / np.linalg.norm(result)


@pytest.fixture
def index(tmp_path, monkeypatch):
    monkeypatch.setenv("FACE_DATA_DIR", str(tmp_path))
    path = tmp_path / "tr-celebrity-index" / "index.json"
    path.parent.mkdir()

    def write(data: object) -> None:
        path.write_text(json.dumps(data), encoding="utf-8")
        load_index(force=True)

    yield write
    celebrity_index._INDEX_CACHE = None


def entries(*vectors: np.ndarray) -> list[dict[str, object]]:
    return [
        {"id": f"p{i}", "name": f"Person {i}", "embeddings": [v.tolist()]}
        for i, v in enumerate(vectors)
    ]


def test_best_entry_above_the_threshold_wins(index) -> None:
    index({"engine": ENGINE, "entries": entries(vector(1), vector(1, 1))})
    match = match_embedding(vector(1, 0.9))
    assert match is not None
    assert (match["id"], match["name"]) == ("p1", "Person 1")
    # A weak resemblance must not name anyone.
    assert match_embedding(vector(1, 0, 2)) is None


def test_vectors_of_another_model_are_ignored(index) -> None:
    index({"engine": "opencv-histogram-f1", "entries": entries(vector(1))})
    assert not has_entries()
    index({"engine": ENGINE, "entries": entries(np.ones(4096) / 64)})
    assert match_embedding(vector(1)) is None


@pytest.mark.parametrize("data", [[], {}, {"engine": ENGINE, "entries": "x"}])
def test_invalid_index_disables_matching(index, data) -> None:
    index(data)
    assert not has_entries()
