from __future__ import annotations

from typing import Any

from azure.identity import ClientSecretCredential
from azure.purview.catalog import PurviewCatalogClient
from azure.purview.datamap import DataMapClient

from purview_dataup.config import PurviewSettings


class PurviewService:
    def __init__(self, settings: PurviewSettings) -> None:
        self._settings = settings
        self._credential = ClientSecretCredential(
            tenant_id=settings.tenant_id,
            client_id=settings.client_id,
            client_secret=settings.client_secret,
        )
        self._datamap = DataMapClient(
            endpoint=settings.base_url,
            credential=self._credential,
        )
        self._catalog = PurviewCatalogClient(
            endpoint=settings.base_url,
            credential=self._credential,
        )

    def list_classification_definitions(self) -> dict[str, Any]:
        response = self._datamap.type_definition.get(type="CLASSIFICATION")
        return serialize(response)

    def test_connection(self) -> dict[str, Any]:
        # Use a small classification-header lookup to validate auth, endpoint, and API reachability.
        headers = self._datamap.type_definition.get_headers(type="CLASSIFICATION")
        return {
            "ok": True,
            "base_url": self._settings.base_url,
            "message": "Successfully connected to Microsoft Purview.",
            "classification_header_count": len(headers),
        }

    def get_classification_definition(self, name: str) -> dict[str, Any]:
        response = self._datamap.type_definition.get_classification_by_name(name)
        return serialize(response)

    def get_entity_classifications(self, guid: str) -> dict[str, Any]:
        response = self._datamap.entity.get_classifications(guid)
        return serialize(response)

    def search_catalog(self, keywords: str, limit: int = 25) -> dict[str, Any]:
        response = self._catalog.discovery.query(
            search_request={
                "keywords": keywords,
                "limit": limit,
            }
        )
        return serialize(response)

    def close(self) -> None:
        self._datamap.close()
        self._catalog.close()
        self._credential.close()


def serialize(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {key: serialize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [serialize(item) for item in value]
    if hasattr(value, "as_dict"):
        return serialize(value.as_dict())
    if hasattr(value, "__dict__"):
        return serialize(
            {
                key: item
                for key, item in vars(value).items()
                if not key.startswith("_")
            }
        )
    return str(value)
