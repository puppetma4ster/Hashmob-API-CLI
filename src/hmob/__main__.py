"""Start hmob and report failures that occur before the CLI is available."""

import sys

from hmob import VERSION_BANNER


def main() -> None:
    """Load and invoke Typer while formatting errors raised before it starts."""
    # The standalone version flags work before any external dependency is loaded.
    if sys.argv[1:] in (["-v"], ["--version"]):
        print(VERSION_BANNER)
        return
    try:
        from hmob.cli import app

        app()
    except ImportError as error:
        name = f" ({error.name})" if error.name else ""  # Optional missing dependency name.
        print(f"[ERROR] Could not load a required dependency{name}.", file=sys.stderr)
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        print("[ERROR] Operation cancelled.", file=sys.stderr)
        raise SystemExit(130) from None
    except Exception as error:
        print(f"[ERROR] Could not start hmob ({type(error).__name__}).", file=sys.stderr)
        raise SystemExit(1) from None

if __name__ == "__main__":
    main()
