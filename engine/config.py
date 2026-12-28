"""Central configuration for the Compute Frontier engine (env settings, read once at import)."""
from __future__ import annotations

import os
import ssl
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_ROOT / ".env", override=False)

# httpx defaults its CA bundle to certifi, which fails to load under some OpenSSL 3
# setups (X509: NO_CERTIFICATE_OR_CRL_FOUND) and 500s every request. The system
# trust store loads fine, so use it — this keeps full TLS verification on.
try:
    HTTPX_VERIFY: "ssl.SSLContext | bool" = ssl.create_default_context()
except Exception:  # noqa: BLE001 — fall back to httpx's default if the system store is unavailable
    HTTPX_VERIFY = True


def _i(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _csv(name: str, default: str) -> list[str]:
    return [s.strip().lower() for s in os.environ.get(name, default).split(",") if s.strip()]


@dataclass
class Config:
    root: Path = _ROOT
    runs_dir: Path = _ROOT / "runs"

    # Loopback by default: the API has no auth, so it shouldn't be on the network unless
    # you ask for it. The UI reaches it through its same-origin /api/engine proxy.
    engine_host: str = field(default_factory=lambda: os.environ.get("ENGINE_HOST", "127.0.0.1"))
    engine_port: int = field(default_factory=lambda: _i("ENGINE_PORT", 8088))
    # Host header values the engine answers to ("*" = any). Blocks DNS rebinding, where a
    # web page points its own domain at 127.0.0.1 to read this API. Add your Tailscale /
    # LAN address here if you call the engine directly from another device.
    allowed_hosts: list[str] = field(default_factory=lambda: _csv("ENGINE_ALLOWED_HOSTS", "localhost,127.0.0.1,::1"))
    # Browser origins allowed to call the engine cross-origin. Empty = none: the UI goes
    # through its own server-side proxy, and requests with no Origin (scripts, curl) are
    # unaffected. Same-origin pages (the engine's own /docs) are always allowed.
    cors_origins: list[str] = field(default_factory=lambda: _csv("ENGINE_CORS_ORIGINS", ""))


CONFIG = Config()
CONFIG.runs_dir.mkdir(exist_ok=True)
