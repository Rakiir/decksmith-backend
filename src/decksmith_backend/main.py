import argparse
import os
import sys

from .decksmith import Decksmith

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Decksmith Backend"
    )
    parser.add_argument("--env", choices=["dev", "prod"], default="dev", help="Run in dev or prod environment?")
    args = parser.parse_args()

    if args.env == "prod" and not os.environ.get("DECKSMITH_SECRET_KEY"):
        sys.exit("DECKSMITH_SECRET_KEY must be set in prod (it signs login cookies). "
                 "Generate one with: python -c 'import secrets; print(secrets.token_hex(32))'")

    service = Decksmith()

    if args.env == "dev":
        service.run_dev()
    elif args.env == "prod":
        service.run_prod()

if __name__ == "__main__":
    main()