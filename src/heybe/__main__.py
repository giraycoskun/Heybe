"""Allow running Heybe with ``python -m heybe``."""

from heybe.cli import app


def main() -> None:
    app()


if __name__ == "__main__":
    main()
