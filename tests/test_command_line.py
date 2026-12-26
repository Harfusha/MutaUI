from pathlib import Path

import pytest

from mutaui.services.command_line import LaunchCommand, parse_launch_command


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ([], {"command": "focus"}),
        (["--doctor"], {"command": "doctor"}),
        (["--open-session", "exact-id"], {"command": "open_session", "session_id": "exact-id"}),
        (
            ["--open-folder", "C:/Sync"],
            {"command": "open_folder", "path": str(Path("C:/Sync").absolute())},
        ),
        (
            ["--open-project", "C:/repo/mutagen.yml"],
            {"command": "open_project", "path": str(Path("C:/repo/mutagen.yml").absolute())},
        ),
    ],
)
def test_cli_routes_are_narrow_and_convert_to_instance_messages(arguments, message):
    assert parse_launch_command(arguments).instance_message() == message


def test_cli_modes_and_target_routes_are_mutually_exclusive():
    with pytest.raises(SystemExit):
        parse_launch_command(["--open-session", "one", "--open-folder", "C:/Sync"])
    assert parse_launch_command(["--self-test"]).self_test
    assert parse_launch_command(["--demo"]).demo
    assert parse_launch_command(["--version"]).version


@pytest.mark.parametrize(
    "command,argument",
    [
        ("open_session", None),
        ("open_folder", "  "),
        ("open_project", "project\x00.yml"),
    ],
)
def test_instance_message_rejects_missing_or_ambiguous_exact_targets(command, argument):
    with pytest.raises(ValueError, match="one non-empty exact argument"):
        LaunchCommand(command=command, argument=argument).instance_message()



@pytest.mark.parametrize("route", ["--open-session", "--open-folder", "--open-project"])
@pytest.mark.parametrize("argument", ["", " \t ", "invalid\x00target"])
def test_parser_rejects_explicit_invalid_target_before_gui(route, argument, capsys):
    with pytest.raises(SystemExit) as error:
        parse_launch_command([route, argument])
    assert error.value.code == 2
    assert "one non-empty exact argument" in capsys.readouterr().err


@pytest.mark.parametrize("route", ["--open-session", "--open-folder", "--open-project"])
def test_parser_rejects_explicit_empty_equals_target(route, capsys):
    with pytest.raises(SystemExit) as error:
        parse_launch_command([route + "="])
    assert error.value.code == 2
    assert "one non-empty exact argument" in capsys.readouterr().err


def test_parser_preserves_nonempty_exact_target():
    assert parse_launch_command(["--open-session", " exact-id "]).argument == " exact-id "
    assert parse_launch_command(["--open-folder", " folder name "]).argument == " folder name "
    assert parse_launch_command(["--open-project", " project.yml "]).argument == " project.yml "
