"""Small, explicit command line surface for MutaUI launch routing."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn, TextIO

from mutaui.adapters._win32_stdio import write_standard_handle

if TYPE_CHECKING:
    from _typeshed import SupportsWrite


def write_launch_output(message: str, *, error: bool = False, file: TextIO | None = None) -> bool:
    """Write command output without replacing, closing, or allocating standard streams."""
    stream = file if file is not None else (sys.stderr if error else sys.stdout)
    try:
        if stream is not None:
            if stream.write(message) != len(message):
                return False
            stream.flush()
        elif sys.platform == "win32":
            write_standard_handle(message.encode("utf-8"), error=error)
        else:
            return False
    except (OSError, ValueError):
        return False
    return True


class _LaunchArgumentParser(argparse.ArgumentParser):
    def print_help(self, file: SupportsWrite[str] | None = None) -> None:
        if file is not None:
            super().print_help(file)
        elif not write_launch_output(self.format_help()):
            raise SystemExit(1)

    def error(self, message: str) -> NoReturn:
        output = f"{self.format_usage()}{self.prog}: error: {message}\n"
        raise SystemExit(2 if write_launch_output(output, error=True) else 1)


@dataclass(frozen=True, slots=True)
class LaunchCommand:
    command: str
    argument: str | None = None
    demo: bool = False
    self_test: bool = False
    version: bool = False
    linux_file_manager_action: str | None = None

    def instance_message(self) -> dict[str, str]:
        if self.command in {"open_session", "open_folder", "open_project"}:
            if self.argument is None or not self.argument.strip() or "\x00" in self.argument:
                raise ValueError("Launch route requires one non-empty exact argument.")
            key = "session_id" if self.command == "open_session" else "path"
            argument = (
                self.argument
                if key == "session_id"
                else str(Path(self.argument).expanduser().absolute())
            )
            return {"command": self.command, key: argument}
        return {"command": self.command}


def _exact_launch_argument(value: str) -> str:
    # Validate explicit routes at the parser boundary, before GUI/profile
    # startup. Keep nonempty IDs and local paths byte-for-byte unchanged.
    if not value.strip() or "\x00" in value:
        raise argparse.ArgumentTypeError("requires one non-empty exact argument.")
    return value


def parse_launch_command(arguments: Sequence[str]) -> LaunchCommand:
    parser = _LaunchArgumentParser(prog="mutagen-control")
    routes = parser.add_mutually_exclusive_group()
    routes.add_argument("--open-session", metavar="EXACT_ID", type=_exact_launch_argument)
    routes.add_argument("--open-folder", metavar="LOCAL_PATH", type=_exact_launch_argument)
    routes.add_argument("--open-project", metavar="PROJECT_FILE", type=_exact_launch_argument)
    routes.add_argument("--doctor", action="store_true")
    routes.add_argument("--demo", action="store_true")
    routes.add_argument("--self-test", action="store_true")
    routes.add_argument("--version", action="store_true")
    routes.add_argument(
        "--install-linux-file-manager-integration",
        dest="linux_file_manager_action",
        action="store_const",
        const="install",
    )
    routes.add_argument(
        "--remove-linux-file-manager-integration",
        dest="linux_file_manager_action",
        action="store_const",
        const="remove",
    )
    routes.add_argument(
        "--migrate-linux-file-manager-integration",
        dest="linux_file_manager_action",
        action="store_const",
        const="migrate",
    )
    parsed = parser.parse_args(list(arguments))
    if parsed.open_session:
        return LaunchCommand("open_session", parsed.open_session)
    if parsed.open_folder:
        return LaunchCommand("open_folder", parsed.open_folder)
    if parsed.open_project:
        return LaunchCommand("open_project", parsed.open_project)
    if parsed.doctor:
        return LaunchCommand("doctor")
    if parsed.demo:
        return LaunchCommand("focus", demo=True)
    if parsed.self_test:
        return LaunchCommand("focus", self_test=True)
    if parsed.version:
        return LaunchCommand("focus", version=True)
    if parsed.linux_file_manager_action:
        return LaunchCommand("focus", linux_file_manager_action=parsed.linux_file_manager_action)
    return LaunchCommand("focus")
