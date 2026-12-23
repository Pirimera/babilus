"""Face detection with an optional index of public figures."""

from __future__ import annotations

import logging

import cv2
import numpy as np

from src import models
from src.celebrity_index import has_entries, match_embedding

logger = logging.getLogger(__name__)


def detect_faces(
    image_bytes: bytes, *, recognize: bool = True
) -> list[dict[str, object]]:
    array = np.frombuffer(image_bytes, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("invalid image data")

    recognize = recognize and has_entries()
    height, width = image.shape[:2]
    faces: list[dict[str, object]] = []
    for face in models.detect(image):
        # A box can extend past the edge of the photo.
        left, top = max(0, round(float(face[0]))), max(0, round(float(face[1])))
        right = min(width, round(float(face[0] + face[2])))
        bottom = min(height, round(float(face[1] + face[3])))
        if right <= left or bottom <= top:
            continue

        celebrity = None
        if recognize:
            try:
                celebrity = match_embedding(models.embed(image, face))
            except (ValueError, cv2.error):
                logger.debug("Celebrity match skipped")

        faces.append(
            {
                "bounding_box": {
                    "x": left,
                    "y": top,
                    "width": right - left,
                    "height": bottom - top,
                },
                "celebrity": celebrity,
            }
        )
    return faces
