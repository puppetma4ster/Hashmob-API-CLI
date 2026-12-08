"""Convert command failures into consistent terminal diagnostics."""

import errno
import os
import sys
from contextlib import suppress

import typer
from rich.console import Console
from rich.text import Text
from typer.core import TyperGroup

try:
    from typer._click.exceptions import ClickException, NoArgsIsHelpError
except ModuleNotFoundError:
    # Typer versions that use Click as a separate dependency.
    from click.exceptions import ClickException, NoArgsIsHelpError

from hashmob.exceptions import HashMobError


def report_error(message: str, console: Console | None = None) -> None:
    """Print a concise error on the supplied or default stderr console."""
    single_line = " ".join(line.strip() for line in message.splitlines() if line.strip())
    with suppress(BrokenPipeError):
        (console or Console(stderr=True)).print(Text.assemble(
            ("[ERROR]", "bold red"), f" {single_line or 'The command failed.'}",
        ))


def _closed_pipe() -> int:
    """Silence further writes to a broken stdout pipe and return its exit code."""
    # Prevent Python from flushing the closed stdout pipe again at shutdown.
    with suppress(OSError, ValueError), open(os.devnull, "w") as sink:
        os.dup2(sink.fileno(), sys.stdout.fileno())
    report_error("The output pipe was closed.")
    return 1


class ErrorHandlingGroup(TyperGroup):
    """Render parser and runtime errors through the same terminal handler."""

    def main(self, *args, standalone_mode: bool = True, **kwargs):
        """Forward Typer invocation options and translate standalone command errors."""
        if not standalone_mode:
            return super().main(*args, standalone_mode=False, **kwargs)

        try:
            code = super().main(*args, standalone_mode=False, **kwargs) or 0  # Process exit status.
            sys.stdout.flush()
        except NoArgsIsHelpError as error:
            report_error("Missing command or required options. Use --help for usage.")
            code = error.exit_code
        except ClickException as error:
            report_error(error.format_message())
            code = error.exit_code
        except (typer.Abort, KeyboardInterrupt, EOFError):
            report_error("Operation cancelled.")
            code = 130
        except BrokenPipeError:
            code = _closed_pipe()
        except SystemExit as error:
            if isinstance(error.__context__, OSError) and error.__context__.errno == errno.EPIPE:
                code = _closed_pipe()
            elif error.code in (None, 0):
                raise
            else:
                code = error.code if isinstance(error.code, int) else 1
                report_error(f"The command exited with status {code}.")
        except (HashMobError, OSError) as error:
            report_error(str(error))
            code = 1
        except MemoryError:
            report_error("The command ran out of memory.")
            code = 1
        except Exception as error:
            report_error(f"An unexpected error occurred ({type(error).__name__}).")
            code = 1
        else:
            if code == 130:
                report_error("Operation cancelled.")
        raise SystemExit(code)
