import argparse
from .decksmith import Decksmith

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Decksmith Backend"
    )
    parser.add_argument("--env", choices=["dev", "prod"], default="dev", help="Run in dev or prod environment?")
    args = parser.parse_args()

    service = Decksmith()

    if args.env == "dev":
        service.run_dev()
    elif args.env == "prod":
        service.run_prod()

if __name__ == "__main__":
    main()