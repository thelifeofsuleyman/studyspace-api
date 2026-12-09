import json
from pathlib import Path

from .api import create_app

SPEC_PATH = Path("docs/openapi.json")


def main():
    SPEC_PATH.write_text(
        json.dumps(create_app().openapi(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
