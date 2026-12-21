"""Label normalization tests."""

from src.label_utils import normalize_labels


def test_dedupe_keeps_highest_confidence() -> None:
    result = normalize_labels([
        {"name": "sandal", "confidence": 0.4},
        {"name": "Sandal", "confidence": 0.85},
        {"name": "SANDAL", "confidence": 0.5},
    ])
    assert len(result) == 1
    assert result[0]["name"] == "Sandal"
    assert result[0]["confidence"] == 0.85


def test_filters_low_confidence() -> None:
    result = normalize_labels([
        {"name": "cat", "confidence": 0.9},
        {"name": "speck", "confidence": 0.1},
    ])
    assert len(result) == 1
    assert result[0]["name"] == "cat"


def test_sorts_by_confidence_desc() -> None:
    result = normalize_labels([
        {"name": "b", "confidence": 0.5},
        {"name": "a", "confidence": 0.9},
    ])
    assert [item["name"] for item in result] == ["a", "b"]
