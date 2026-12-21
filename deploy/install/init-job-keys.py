"""Initialize a private gateway and consumer keyring once, without printing key material."""

import base64
import json
import os
import sys
from pathlib import Path


def initialize(path: Path) -> bool:
    key = base64.b64encode(os.urandom(32)).decode("ascii")
    content = (
        "JOB_SECRET_ACTIVE_VERSION=v1\nJOB_SECRET_KEYS="
        + json.dumps({"v1": key})
        + "\n"
    )
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        output.write(content)
    return True


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit(
            "Usage: python3 deploy/install/init-job-keys.py [deployment-directory]"
        )
    root = (
        Path(sys.argv[1]) if len(sys.argv) == 2 else Path(__file__).resolve().parents[2]
    )
    if initialize(root / ".job-keys.env"):
        print("Created .job-keys.env. Back it up separately from the database.")
    else:
        print("Preserved existing .job-keys.env.")
