"""One operator-owned text endpoint with a fixed IP, TLS identity and trust root."""

from __future__ import annotations

import base64
import http.client
import ipaddress
import json
import re
import socket
import ssl
from collections.abc import Mapping
from dataclasses import dataclass, field

FIELDS = ("ID", "MODEL", "HOST", "IP", "PORT", "CA_DER", "TOKEN")
KEYS = frozenset("BABILUS_REMOTE_" + field_name for field_name in FIELDS)
PRIVATE = tuple(
    ipaddress.ip_network(net)
    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


@dataclass(frozen=True, repr=False)
class Remote:
    identifier: str
    model: str
    host: str
    ip: str
    port: int
    token: str = field(repr=False)
    tls: ssl.SSLContext = field(repr=False)

    @property
    def authority(self) -> str:
        return f"{self.host}:{self.port}"

    def probe(self) -> None:
        """Check TLS, credential and advertised model without sending tenant text."""
        connection = http.client.HTTPSConnection(
            self.host, self.port, timeout=5, context=self.tls
        )
        try:
            with socket.create_connection((self.ip, self.port), timeout=5) as raw:
                connection.sock = self.tls.wrap_socket(raw, server_hostname=self.host)
                connection.request(
                    "GET",
                    "/v1/models",
                    headers={"Authorization": f"Bearer {self.token}"},
                )
                response = connection.getresponse()
                if (
                    response.status != 200
                    or response.headers.get_content_type() != "application/json"
                ):
                    raise ValueError("Remote model discovery failed")
                body = response.read(1048577)
                if len(body) <= 1048576:
                    doc = json.loads(body)
                    if (
                        isinstance(doc, dict)
                        and doc.get("error") is None
                        and isinstance(doc.get("data"), list)
                        and any(
                            isinstance(entry, dict) and entry.get("id") == self.model
                            for entry in doc["data"]
                        )
                    ):
                        return
                raise ValueError("Remote model not advertised")
        finally:
            connection.close()


def remote_target(env: Mapping[str, str], *, cpu: bool) -> Remote | None:
    """Only cpu-remote can consume this dedicated credential."""
    if env.get("BABILUS_DEPLOYMENT_PROFILE") != "cpu-remote":
        if KEYS.intersection(env):
            raise ValueError("Remote settings require cpu-remote")
        return None
    try:
        identity, model, host, ip, raw_port, ca, token = (
            env["BABILUS_REMOTE_" + name] for name in FIELDS
        )
        address = ipaddress.IPv4Address(ip)
        port = int(raw_port)
        if not (
            cpu
            and re.fullmatch(r"[a-z][a-z0-9_-]{0,62}", identity)
            and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,127}", model)
            and len(host) <= 253
            and "." in host
            and re.fullmatch("[a-z]+", host.split(".")[-1])
            and all(
                re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                for label in host.split(".")
            )
            and str(port) == raw_port
            and 0 < port <= 65535
            and (
                any(address in net for net in PRIVATE)
                or (ip == "127.0.0.1" and port >= 1024)
            )
            and re.fullmatch("[a-zA-Z0-9._~+/=-]{16,4096}", token)
        ):
            raise ValueError
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.hostname_checks_common_name = False
        tls.load_verify_locations(cadata=base64.b64decode(ca, validate=True))
        return Remote(identity, model, host, ip, port, token, tls)
    except (KeyError, ValueError, TypeError, ssl.SSLError):
        raise ValueError("Invalid private model registration") from None
