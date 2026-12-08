"""Start HashMob and report failures that occur before the CLI is available."""

import sys


def main() -> None:
    """Load and invoke Typer while formatting errors raised before it starts."""
    try:
        from hashmob.cli import app

        app()
    except ImportError as error:
        name = f" ({error.name})" if error.name else ""  # Optional missing dependency name.
        print(f"[ERROR] Could not load a required dependency{name}.", file=sys.stderr)
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        print("[ERROR] Operation cancelled.", file=sys.stderr)
        raise SystemExit(130) from None
    except Exception as error:
        print(f"[ERROR] Could not start HashMob ({type(error).__name__}).", file=sys.stderr)
        raise SystemExit(1) from None

if __name__ == "__main__":
    main()
