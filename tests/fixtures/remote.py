"""Generate a one-use CA and a DNS-only service certificate for loopback tests."""

import base64
import ssl
import subprocess
from pathlib import Path


def certificate(directory: Path) -> tuple[ssl.SSLContext, dict[str, str]]:
    def run(*args: str) -> bytes:
        return subprocess.run(
            ["openssl", *args], cwd=directory, check=True, capture_output=True
        ).stdout

    create = (
        "req",
        "-new",
        "-nodes",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:P-256",
    )
    run(
        *create,
        "-x509",
        "-days",
        "2",
        "-subj",
        "/CN=Fixture CA",
        "-addext",
        "basicConstraints=critical,CA:TRUE",
        "-keyout",
        "ca.key",
        "-out",
        "ca.pem",
    )
    run(
        *create,
        "-subj",
        "/CN=model.test",
        "-keyout",
        "server.key",
        "-out",
        "server.csr",
    )
    (directory / "extensions").write_text(
        "subjectAltName=DNS:model.test\nextendedKeyUsage=serverAuth\n"
    )
    run(
        "x509",
        "-req",
        "-in",
        "server.csr",
        "-days",
        "2",
        "-CA",
        "ca.pem",
        "-CAkey",
        "ca.key",
        "-CAcreateserial",
        "-extfile",
        "extensions",
        "-out",
        "server.pem",
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(directory / "server.pem", directory / "server.key")
    return context, {
        "BABILUS_REMOTE_ID": "lab",
        "BABILUS_REMOTE_IP": "127.0.0.1",
        "BABILUS_REMOTE_HOST": "model.test",
        "BABILUS_REMOTE_PORT": "4443",
        "BABILUS_REMOTE_MODEL": "org/fixture",
        "BABILUS_REMOTE_CA_DER": base64.b64encode(
            run("x509", "-in", "ca.pem", "-outform", "DER")
        ).decode(),
        "BABILUS_REMOTE_TOKEN": "synthetic-remote-token",
    }
