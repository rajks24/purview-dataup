from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class PurviewSettings:
    base_url: str
    tenant_id: str
    client_id: str
    client_secret: str


def load_settings() -> PurviewSettings:
    load_dotenv()

    base_url = _required("PURVIEW_BASE_URL")
    tenant_id = _required("PURVIEW_TENANT_ID")
    client_id = _required("PURVIEW_CLIENT_ID")
    client_secret = _required("PURVIEW_CLIENT_SECRET")

    return PurviewSettings(
        base_url=base_url.rstrip("/"),
        tenant_id=tenant_id,
        client_id=client_id,
        client_secret=client_secret,
    )


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"Missing required environment variable: {name}")
    return value
