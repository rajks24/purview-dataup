from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

from dotenv import load_dotenv


@dataclass(frozen=True)
class PurviewSettings:
    base_url: str
    tenant_id: str | None
    client_id: str | None
    client_secret: str | None

    @property
    def auth_mode(self) -> Literal["service_principal", "azure_cli"]:
        if self.tenant_id and self.client_id and self.client_secret:
            return "service_principal"
        return "azure_cli"


def load_settings() -> PurviewSettings:
    load_dotenv()

    base_url = _required("PURVIEW_BASE_URL")
    tenant_id = _optional("PURVIEW_TENANT_ID")
    client_id = _optional("PURVIEW_CLIENT_ID")
    client_secret = _optional("PURVIEW_CLIENT_SECRET")

    provided = [tenant_id, client_id, client_secret]
    if any(provided) and not all(provided):
        raise ValueError(
            "For service principal auth, set PURVIEW_TENANT_ID, PURVIEW_CLIENT_ID, "
            "and PURVIEW_CLIENT_SECRET together. Otherwise leave all three unset and use az login."
        )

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


def _optional(name: str) -> str | None:
    value = os.getenv(name, "").strip()
    return value or None
