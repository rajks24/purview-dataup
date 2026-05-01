from __future__ import annotations

import sys
from pathlib import Path


def bootstrap() -> None:
    project_root = Path(__file__).resolve().parent
    src_path = project_root / "src"
    if str(src_path) not in sys.path:
        sys.path.insert(0, str(src_path))


def main() -> None:
    bootstrap()
    try:
        from purview_dataup.cli import main as cli_main
    except ModuleNotFoundError as exc:
        missing = exc.name or "a required dependency"
        raise SystemExit(
            "Missing Python dependency: "
            f"{missing}. Install project dependencies in this interpreter with "
            "'python -m pip install -e .' and then retry."
        ) from exc

    cli_main()


if __name__ == "__main__":
    main()
