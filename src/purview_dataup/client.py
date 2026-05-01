from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any

from azure.core.credentials import TokenCredential
from azure.core.exceptions import ClientAuthenticationError, HttpResponseError
from azure.identity import AzureCliCredential, ClientSecretCredential
from azure.purview.catalog import PurviewCatalogClient
from azure.purview.datamap import DataMapClient

from purview_dataup.config import PurviewSettings

PURVIEW_SCOPE = "https://purview.azure.net/.default"


class PurviewService:
    def __init__(self, settings: PurviewSettings) -> None:
        self._settings = settings
        self._credential = build_credential(settings)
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

    def list_classification_inventory(
        self,
        *,
        name_contains: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        headers = self._datamap.type_definition.get_headers(type="CLASSIFICATION")
        items = [serialize(header) for header in headers]

        if name_contains:
            needle = name_contains.casefold()
            items = [
                item
                for item in items
                if needle in str(item.get("name", "")).casefold()
            ]

        items.sort(key=lambda item: str(item.get("name", "")).casefold())

        if limit is not None:
            items = items[:limit]

        return {
            "base_url": self._settings.base_url,
            "total": len(items),
            "items": [classification_summary(item) for item in items],
        }

    def test_connection(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "ok": False,
            "base_url": self._settings.base_url,
            "auth_mode": self._settings.auth_mode,
        }

        try:
            token = self._credential.get_token(PURVIEW_SCOPE)
            result["authenticated"] = True
            result["token_acquired"] = True
            result["token_expires_on"] = token.expires_on
        except ClientAuthenticationError as exc:
            result["authenticated"] = False
            result["token_acquired"] = False
            result["authorized"] = False
            result["message"] = "Authentication failed."
            result["detail"] = str(exc)
            if self._settings.auth_mode == "azure_cli":
                result["hint"] = "Run 'az login' and ensure you are in the correct tenant/subscription."
            return result

        try:
            # A small Data Map request is enough to validate Purview reachability and data-plane access.
            headers = self._datamap.type_definition.get_headers(type="CLASSIFICATION")
            result["ok"] = True
            result["authorized"] = True
            result["classification_header_count"] = len(headers)
            result["message"] = "Successfully connected to Microsoft Purview."
            result["role_check"] = (
                "Purview data-plane access works. Your identity has at least enough access for this read operation."
            )
            return result
        except HttpResponseError as exc:
            result["authorized"] = False
            result["status_code"] = exc.status_code
            result["message"] = "Authenticated to Microsoft Entra ID, but the Purview API request failed."
            result["detail"] = exc.message or str(exc)
            if exc.status_code == 403:
                result["role_check"] = (
                    "Your identity is valid, but it likely does not have the required Purview collection role "
                    "such as Data Reader or Data Curator for this account or collection."
                )
            return result

    def show_azure_context(self) -> dict[str, Any]:
        if self._settings.auth_mode != "azure_cli":
            return {
                "ok": True,
                "auth_mode": self._settings.auth_mode,
                "message": "Azure CLI context is not used because service principal auth is configured.",
                "tenant_id": self._settings.tenant_id,
                "client_id": self._settings.client_id,
            }

        az_executable = find_azure_cli()
        if az_executable is None:
            return {
                "ok": False,
                "auth_mode": self._settings.auth_mode,
                "message": "Azure CLI is not installed or not found on PATH.",
            }

        try:
            completed = subprocess.run(
                [az_executable, "account", "show", "--output", "json"],
                check=True,
                capture_output=True,
                text=True,
            )
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or str(exc)).strip()
            return {
                "ok": False,
                "auth_mode": self._settings.auth_mode,
                "message": "Unable to read Azure CLI account context.",
                "detail": detail,
                "hint": "Run 'az login' and select the correct tenant/subscription.",
            }

        payload = json.loads(completed.stdout)
        return {
            "ok": True,
            "auth_mode": self._settings.auth_mode,
            "tenant_id": payload.get("tenantId"),
            "subscription_id": payload.get("id"),
            "subscription_name": payload.get("name"),
            "user": payload.get("user"),
            "environment_name": payload.get("environmentName"),
            "is_default": payload.get("isDefault"),
        }

    def get_classification_definition(self, name: str) -> dict[str, Any]:
        response = self._datamap.type_definition.get_classification_by_name(name)
        return serialize(response)

    def inspect_classification(
        self,
        name: str,
        *,
        asset_limit: int = 25,
        include_entity_details: bool = False,
    ) -> dict[str, Any]:
        definition = self.get_classification_definition(name)
        usage = self._catalog.discovery.query(
            search_request={
                "keywords": None,
                "limit": asset_limit,
                "filter": {
                    "classification": name,
                },
                "facets": [
                    {"facet": "assetType", "count": 10},
                    {"facet": "entityType", "count": 10},
                    {"facet": "label", "count": 10},
                    {"facet": "term", "count": 10},
                ],
            }
        )
        usage_payload = serialize(usage)
        assets = usage_payload.get("value", []) or []

        if include_entity_details:
            detailed_assets: list[dict[str, Any]] = []
            for asset in assets:
                guid = asset.get("id")
                if not guid:
                    detailed_assets.append(asset)
                    continue
                try:
                    entity = self.get_entity_details(guid)
                except HttpResponseError as exc:
                    detailed_assets.append(
                        {
                            "asset": asset,
                            "entity_error": exc.message or str(exc),
                        }
                    )
                    continue
                detailed_assets.append(
                    {
                        "asset": asset,
                        "entity": entity,
                    }
                )
        else:
            detailed_assets = assets

        return {
            "classification": classification_profile(definition),
            "definition": definition,
            "usage_summary": {
                "matched_assets": usage_payload.get("@search.count"),
                "count_is_approximate": usage_payload.get("@search.count.approximate"),
                "continuation_token": usage_payload.get("continuationToken"),
                "facets": usage_payload.get("@search.facets"),
            },
            "assets": detailed_assets,
        }

    def get_entity_classifications(self, guid: str) -> dict[str, Any]:
        response = self._datamap.entity.get_classifications(guid)
        return serialize(response)

    def get_entity_details(self, guid: str) -> dict[str, Any]:
        response = self._datamap.entity.get(guid, min_ext_info=False, ignore_relationships=False)
        return serialize(response)

    def search_catalog(self, keywords: str, limit: int = 25) -> dict[str, Any]:
        response = self._catalog.discovery.query(
            search_request={
                "keywords": keywords,
                "limit": limit,
            }
        )
        return serialize(response)

    def search_assets_by_classification(
        self,
        classification_name: str,
        *,
        limit: int = 25,
    ) -> dict[str, Any]:
        response = self._catalog.discovery.query(
            search_request={
                "keywords": None,
                "limit": limit,
                "filter": {
                    "classification": classification_name,
                },
                "facets": [
                    {"facet": "assetType", "count": 10},
                    {"facet": "entityType", "count": 10},
                    {"facet": "label", "count": 10},
                    {"facet": "term", "count": 10},
                ],
            }
        )
        return serialize(response)

    def close(self) -> None:
        self._datamap.close()
        self._catalog.close()
        self._credential.close()


def build_credential(settings: PurviewSettings) -> TokenCredential:
    if settings.auth_mode == "service_principal":
        return ClientSecretCredential(
            tenant_id=settings.tenant_id,
            client_id=settings.client_id,
            client_secret=settings.client_secret,
        )
    return AzureCliCredential(tenant_id=settings.tenant_id)


def find_azure_cli() -> str | None:
    for candidate in ("az.cmd", "az.exe", "az"):
        path = shutil.which(candidate)
        if path:
            return path
    return None


def classification_summary(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "guid": item.get("guid"),
        "name": item.get("name"),
        "category": item.get("category"),
        "service_type": item.get("serviceType"),
        "type_version": item.get("typeVersion"),
    }


def classification_profile(definition: dict[str, Any]) -> dict[str, Any]:
    return {
        "guid": definition.get("guid"),
        "name": definition.get("name"),
        "description": definition.get("description"),
        "super_types": sorted((definition.get("superTypes") or {}).keys()),
        "service_type": definition.get("serviceType"),
        "type_version": definition.get("typeVersion"),
        "entity_types": definition.get("entityTypes"),
        "attribute_count": len(definition.get("attributeDefs") or []),
        "options": definition.get("options"),
    }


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
