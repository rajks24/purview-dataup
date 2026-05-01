from __future__ import annotations

import csv
import json
import re
import shutil
import subprocess
from pathlib import Path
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

    def build_classification_report(
        self,
        name: str,
        *,
        asset_limit: int = 25,
        output_dir: str | None = None,
    ) -> dict[str, Any]:
        definition = self.get_classification_definition(name)
        search_payload = self.search_assets_by_classification(name, limit=asset_limit)
        assets = search_payload.get("value", []) or []

        entity_reports: list[dict[str, Any]] = []
        for asset in assets:
            guid = asset.get("id")
            entity_payload: dict[str, Any] | None = None
            classifications_payload: dict[str, Any] | None = None
            entity_error: str | None = None
            classifications_error: str | None = None

            if guid:
                try:
                    entity_payload = self.get_entity_details(guid)
                except HttpResponseError as exc:
                    entity_error = exc.message or str(exc)

                try:
                    classifications_payload = self.get_entity_classifications(guid)
                except HttpResponseError as exc:
                    classifications_error = exc.message or str(exc)

            entity_reports.append(
                {
                    "asset": asset,
                    "entity": entity_payload,
                    "entity_error": entity_error,
                    "classifications": classifications_payload,
                    "classifications_error": classifications_error,
                }
            )

        report = {
            "report_type": "classification_report",
            "classification_name": name,
            "base_url": self._settings.base_url,
            "classification": classification_profile(definition),
            "definition": definition,
            "usage_summary": {
                "matched_assets": search_payload.get("@search.count"),
                "count_is_approximate": search_payload.get("@search.count.approximate"),
                "continuation_token": search_payload.get("continuationToken"),
                "facets": search_payload.get("@search.facets"),
            },
            "sample_assets": assets,
            "entity_reports": entity_reports,
        }

        report_dir = Path(output_dir) if output_dir else default_report_dir(name)
        write_classification_report(report_dir, report)

        return {
            "ok": True,
            "message": "Classification report written successfully.",
            "report_dir": str(report_dir),
            "report_file": str(report_dir / "report.json"),
            "classification_name": name,
            "sample_asset_count": len(assets),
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


def default_report_dir(classification_name: str) -> Path:
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", classification_name).strip("_") or "classification"
    return Path("reports") / safe_name


def write_json_file(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_csv_file(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: stringify_csv_value(row.get(key)) for key in fieldnames})


def write_classification_report(report_dir: Path, report: dict[str, Any]) -> None:
    report_dir.mkdir(parents=True, exist_ok=True)
    write_json_file(report_dir / "report.json", report)
    write_json_file(report_dir / "definition.json", report["definition"])
    write_json_file(report_dir / "classification-summary.json", report["classification"])
    write_json_file(report_dir / "usage-summary.json", report["usage_summary"])
    write_json_file(report_dir / "sample-assets.json", report["sample_assets"])
    write_csv_exports(report_dir, report)

    entities_dir = report_dir / "entities"
    for index, item in enumerate(report["entity_reports"], start=1):
        guid = item.get("asset", {}).get("id") or f"asset_{index}"
        safe_guid = re.sub(r"[^A-Za-z0-9._-]+", "_", str(guid))
        write_json_file(entities_dir / f"{index:03d}-{safe_guid}.json", item)


def write_csv_exports(report_dir: Path, report: dict[str, Any]) -> None:
    classification = report["classification"]
    write_csv_file(
        report_dir / "classification-summary.csv",
        [classification],
        [
            "guid",
            "name",
            "description",
            "super_types",
            "service_type",
            "type_version",
            "entity_types",
            "attribute_count",
            "options",
        ],
    )

    asset_rows = [asset_row(asset) for asset in report["sample_assets"]]
    write_csv_file(
        report_dir / "sample-assets.csv",
        asset_rows,
        [
            "id",
            "name",
            "qualifiedName",
            "entityType",
            "assetType",
            "classification",
            "label",
            "term",
            "description",
            "owner",
        ],
    )

    entity_rows = [entity_report_row(item) for item in report["entity_reports"]]
    write_csv_file(
        report_dir / "entity-reports.csv",
        entity_rows,
        [
            "asset_id",
            "asset_name",
            "entity_type",
            "qualified_name",
            "classification_names",
            "entity_status",
            "classifications_status",
            "entity_error",
            "classifications_error",
        ],
    )

    facets = report.get("usage_summary", {}).get("facets") or {}
    write_csv_file(
        report_dir / "facet-asset-type.csv",
        facet_rows(facets.get("assetType")),
        ["value", "count"],
    )
    write_csv_file(
        report_dir / "facet-entity-type.csv",
        facet_rows(facets.get("entityType")),
        ["value", "count"],
    )
    write_csv_file(
        report_dir / "facet-label.csv",
        facet_rows(facets.get("label")),
        ["value", "count"],
    )
    write_csv_file(
        report_dir / "facet-term.csv",
        facet_rows(facets.get("term")),
        ["value", "count"],
    )


def asset_row(asset: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": asset.get("id"),
        "name": asset.get("name"),
        "qualifiedName": asset.get("qualifiedName"),
        "entityType": asset.get("entityType"),
        "assetType": asset.get("assetType"),
        "classification": asset.get("classification"),
        "label": asset.get("label"),
        "term": asset.get("term"),
        "description": asset.get("description"),
        "owner": asset.get("owner"),
    }


def entity_report_row(item: dict[str, Any]) -> dict[str, Any]:
    asset = item.get("asset") or {}
    entity = item.get("entity") or {}
    entity_payload = entity.get("entity") if isinstance(entity.get("entity"), dict) else entity
    classifications = item.get("classifications") or []
    classification_names = [
        classification.get("typeName")
        for classification in classifications
        if isinstance(classification, dict) and classification.get("typeName")
    ]
    return {
        "asset_id": asset.get("id"),
        "asset_name": asset.get("name"),
        "entity_type": asset.get("entityType") or entity_payload.get("typeName"),
        "qualified_name": asset.get("qualifiedName")
        or nested_get(entity_payload, "attributes", "qualifiedName"),
        "classification_names": classification_names,
        "entity_status": "ok" if item.get("entity_error") is None else "error",
        "classifications_status": "ok" if item.get("classifications_error") is None else "error",
        "entity_error": item.get("entity_error"),
        "classifications_error": item.get("classifications_error"),
    }


def facet_rows(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    return [
        {
            "value": item.get("value"),
            "count": item.get("count"),
        }
        for item in items
        if isinstance(item, dict)
    ]


def nested_get(payload: dict[str, Any], *keys: str) -> Any:
    current: Any = payload
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def stringify_csv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return str(value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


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
