from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from azure.core.exceptions import HttpResponseError

from purview_dataup.client import PurviewService
from purview_dataup.config import load_settings


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    try:
        settings = load_settings()
        service = PurviewService(settings)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    try:
        if args.command == "test-connection":
            payload = service.test_connection()
        elif args.command == "show-azure-context":
            payload = service.show_azure_context()
        elif args.command == "list-classification-defs":
            payload = service.list_classification_definitions()
        elif args.command == "get-classification-def":
            payload = service.get_classification_definition(args.name)
        elif args.command == "get-entity-classifications":
            payload = service.get_entity_classifications(args.guid)
        elif args.command == "search":
            payload = service.search_catalog(args.keywords, limit=args.limit)
        else:
            raise SystemExit(f"Unsupported command: {args.command}")

        emit_payload(payload, output_path=args.output)
    except HttpResponseError as exc:
        detail = exc.message or str(exc)
        raise SystemExit(f"Purview API request failed: {detail}") from exc
    finally:
        service.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="purview-dataup",
        description="Access Microsoft Purview classification data with the Python SDK.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    test_connection = subparsers.add_parser(
        "test-connection",
        help="Validate credentials and endpoint with a small Purview SDK request.",
    )
    test_connection.add_argument("--output", help="Write JSON output to a file.")

    show_context = subparsers.add_parser(
        "show-azure-context",
        help="Print the current Azure CLI tenant and subscription context.",
    )
    show_context.add_argument("--output", help="Write JSON output to a file.")

    list_defs = subparsers.add_parser(
        "list-classification-defs",
        help="List classification definitions stored in Purview.",
    )
    list_defs.add_argument("--output", help="Write JSON output to a file.")

    get_def = subparsers.add_parser(
        "get-classification-def",
        help="Get a classification definition by name.",
    )
    get_def.add_argument("name", help="Purview classification name.")
    get_def.add_argument("--output", help="Write JSON output to a file.")

    get_entity = subparsers.add_parser(
        "get-entity-classifications",
        help="Get classifications applied to a Purview entity GUID.",
    )
    get_entity.add_argument("guid", help="Purview entity GUID.")
    get_entity.add_argument("--output", help="Write JSON output to a file.")

    search = subparsers.add_parser(
        "search",
        help="Run a simple Purview catalog search.",
    )
    search.add_argument("keywords", help="Search keywords.")
    search.add_argument(
        "--limit",
        type=int,
        default=25,
        help="Maximum number of search results to request.",
    )
    search.add_argument("--output", help="Write JSON output to a file.")

    return parser


def emit_payload(payload: Any, output_path: str | None) -> None:
    text = json.dumps(payload, indent=2, sort_keys=True)
    if output_path:
        Path(output_path).write_text(text + "\n", encoding="utf-8")
        print(f"Wrote output to {output_path}")
        return
    print(text)
