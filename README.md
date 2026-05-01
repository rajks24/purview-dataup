# purview-dataup

Small Python CLI project for connecting to Microsoft Purview and reading classification metadata from the Purview Data Map.

## What this project does

- Authenticates with either:
  - local `az login`
  - service principal credentials from `.env`
- Connects to Microsoft Purview using the Python SDK
- Lists classification definitions stored in Purview
- Lists classification inventory summaries for easier discovery
- Fetches one classification definition by name
- Inspects one classification together with sample asset usage
- Searches for assets tagged with a given classification
- Fetches the full entity payload for a specific asset GUID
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
- Purview roles such as `Data Reader` or `Data Curator`, depending on the operations you need

For authentication you can use either:

- Local development: `az login`
- Automation or non-interactive use: service principal via `PURVIEW_TENANT_ID`, `PURVIEW_CLIENT_ID`, and `PURVIEW_CLIENT_SECRET`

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

For local Azure CLI auth, only `PURVIEW_BASE_URL` is required.

For service principal auth, set all of:

- `PURVIEW_TENANT_ID`
- `PURVIEW_CLIENT_ID`
- `PURVIEW_CLIENT_SECRET`

## Usage

Run through the current Python interpreter without relying on an installed script path:

```bash
python main.py show-azure-context
python main.py test-connection
```

List classification definitions:

```bash
.venv/bin/purview-dataup list-classification-defs
```

Test credentials and endpoint first:

```bash
.venv/bin/purview-dataup test-connection
```

Show the current Azure CLI account context:

```bash
.venv/bin/purview-dataup show-azure-context
```

If you want to use your local Azure login first:

```bash
az login
.venv/bin/purview-dataup show-azure-context
.venv/bin/purview-dataup test-connection
```

On Windows PowerShell, using `main.py` is usually simpler than calling the generated `.exe`:

```powershell
python .\main.py show-azure-context
python .\main.py test-connection
python .\main.py discover-classifications
python .\main.py list-classification-defs
```

If you prefer the installed entry point, you can still use:

```powershell
purview-dataup show-azure-context
.venv/bin/purview-dataup show-azure-context
.venv/bin/purview-dataup test-connection
```

Get one classification definition by name:

```bash
.venv/bin/purview-dataup get-classification-def MICROSOFT.PERSONAL.EMAIL
```

Discover available classification names first:

```bash
python main.py discover-classifications
python main.py discover-classifications --name-contains email
```

Inspect one classification and see sample assets using it:

```bash
python main.py inspect-classification MICROSOFT.PERSONAL.EMAIL
python main.py inspect-classification MICROSOFT.PERSONAL.EMAIL --asset-limit 10 --include-entity-details
```

Search assets by classification:

```bash
python main.py search-assets-by-classification MICROSOFT.PERSONAL.EMAIL
```

Get the full entity for one asset GUID returned by search:

```bash
python main.py get-entity <entity-guid>
```

Get classifications applied to an entity:

```bash
.venv/bin/purview-dataup get-entity-classifications <entity-guid>
```

## Suggested workflow for classifications

1. Run `python main.py discover-classifications` to see what classification names exist in your Purview account.
2. Pick one classification name and run `python main.py inspect-classification <name>`.
3. Review the returned definition details such as description, super types, entity types, and attributes.
4. Review the sample assets using that classification and copy a returned asset GUID if you need deeper inspection.
5. Run `python main.py get-entity <guid>` or `python main.py get-entity-classifications <guid>` for asset-level details.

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
- `test-connection` checks two things separately:
  - authentication to Microsoft Entra ID
  - authorization to read from the Purview Data Map
- A `403` from `test-connection` usually means your identity is valid but is missing a Purview collection role such as `Data Reader`.
