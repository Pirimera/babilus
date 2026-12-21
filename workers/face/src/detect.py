"""Face detection — F1 CPU path with optional TR celebrity index."""

from __future__ import annotations

import logging
import threading

import cv2
import numpy as np

from src.celebrity_index import match_face_crop

logger = logging.getLogger(__name__)

_DETECTION_LOCK = threading.Lock()
_CASCADE = cv2.CascadeClassifier(
    cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
)


def detect_faces(
    image_bytes: bytes, *, recognize: bool = True
) -> list[dict[str, object]]:
    array = np.frombuffer(image_bytes, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("invalid image data")

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    # The classifier owns mutable per-detection state.
    with _DETECTION_LOCK:
        regions = _CASCADE.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=4, minSize=(32, 32)
        )

    faces: list[dict[str, object]] = []
    for x, y, w, h in regions:
        celebrity = None
        if recognize:
            crop = image[y : y + h, x : x + w]
            try:
                celebrity = match_face_crop(crop)
            except Exception:  # noqa: BLE001
                logger.debug("Celebrity match skipped")

        faces.append(
            {
                "bounding_box": {
                    "x": int(x),
                    "y": int(y),
                    "width": int(w),
                    "height": int(h),
                },
                "celebrity": celebrity,
            }
        )
    return faces
