# purview-dataup

Small Python CLI project for connecting to Microsoft Purview with a service principal and reading classification metadata from the Purview Data Map.

## What this project does

- Authenticates with `tenant_id`, `client_id`, and `client_secret`
- Connects to Microsoft Purview using the Python SDK
- Lists classification definitions stored in Purview
- Fetches one classification definition by name
- Fetches classifications attached to an entity GUID
- Optionally runs a catalog search

## Supported endpoint format

Set `PURVIEW_BASE_URL` to your Purview data plane base URL.

Examples:

- Classic Purview endpoint: `https://<account-name>.purview.azure.com`
- New portal endpoint: `https://api.purview-service.microsoft.com`

This project is focused on catalog and Data Map access for classifications, not scan administration.

## Prerequisites

- Python 3.10 to 3.12 recommended
- A Microsoft Purview account
- A Microsoft Entra application with:
  - tenant ID
  - client ID
  - client secret
- Purview roles such as `Data Reader` or `Data Curator`, depending on the operations you need

## Quick start

1. Create a virtual environment:

```bash
uv venv --python 3.10 .venv
```

2. Install dependencies:

```bash
.venv/bin/python -m ensurepip
.venv/bin/python -m pip install -e .
```

3. Create your env file:

```bash
cp .env.example .env
```

4. Update `.env` with your Purview values.

## Usage

List classification definitions:

```bash
.venv/bin/purview-dataup list-classification-defs
```

Test credentials and endpoint first:

```bash
.venv/bin/purview-dataup test-connection
```

Get one classification definition by name:

```bash
.venv/bin/purview-dataup get-classification-def MICROSOFT.PERSONAL.EMAIL
```

Get classifications applied to an entity:

```bash
.venv/bin/purview-dataup get-entity-classifications <entity-guid>
```

Search the catalog:

```bash
.venv/bin/purview-dataup search "customer"
```

Pretty-print raw JSON to a file:

```bash
.venv/bin/purview-dataup list-classification-defs --output classifications.json
```

## Project structure

```text
.
├── .env.example
├── .gitignore
├── README.md
├── pyproject.toml
└── src
    └── purview_dataup
        ├── __init__.py
        ├── cli.py
        ├── client.py
        └── config.py
```

## Notes

- The Purview SDK packages are still older beta releases, so newer local Python versions such as 3.14 may fail to install them.
- If your organization uses the new Purview portal endpoint, keep the exact base URL consistent with your environment.
