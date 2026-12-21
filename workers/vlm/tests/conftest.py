"""Small, valid input so model-failure tests genuinely reach inference."""

import base64
import io

import pytest
from PIL import Image


@pytest.fixture
def image_base64() -> str:
    with io.BytesIO() as buffer:
        Image.new("RGB", (4, 4), "white").save(buffer, "PNG")
        return base64.b64encode(buffer.getvalue()).decode()
