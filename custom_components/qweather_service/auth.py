"""Local Ed25519 JWT signing; no secrets in errors or repr."""
import base64
import json
import re
import time
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def normalize_host(value):
    value = str(value).strip().lower()
    parsed = urlsplit(value if "://" in value else "https://" + value)
    if (parsed.scheme != "https" or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment or not re.fullmatch(
                r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+qweatherapi\.com",
                parsed.netloc)):
        raise ValueError("invalid_host")
    return parsed.netloc


def b64(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


class JWT:
    def __init__(self, config, clock=time.time):
        self.host = normalize_host(config["api_host"])
        self._ids = {name: str(config[field]).strip() for name, field in
                     (("iss", "developer_id"), ("sub", "project_id"), ("kid", "credential_id"))}
        if not all(re.fullmatch(r"[A-Za-z0-9]{1,64}", v) for v in self._ids.values()):
            raise ValueError("invalid_id")
        try:
            self._key = load_pem_private_key(config["private_key"].strip().encode(), password=None)
        except (ValueError, TypeError) as exc:
            raise ValueError("invalid_private_key") from None
        if not isinstance(self._key, Ed25519PrivateKey):
            raise ValueError("invalid_private_key")
        self._clock = clock
        self._token = None
        self._expires = 0

    def token(self):
        now = int(self._clock())
        if self._token and now + 60 < self._expires:
            return self._token
        self._expires = now + 900
        head = {"alg": "EdDSA", "kid": self._ids["kid"]}
        payload = {"iss": self._ids["iss"], "sub": self._ids["sub"],
                   "iat": now - 30, "exp": self._expires}
        message = ".".join(b64(json.dumps(x, separators=(",", ":")).encode())
                           for x in (head, payload))
        self._token = message + "." + b64(self._key.sign(message.encode()))
        return self._token
