"""Coverage exclusions describe Python statements, not ordinary text or name prefixes."""

import runpy
from pathlib import Path
from types import SimpleNamespace

import coverage
import pytest

CONFIGURATION = Path(__file__).resolve().parents[1] / "pyproject.toml"


def _measure(tmp_path, source, invoke):
    sample = tmp_path / "coverage_configuration_sample.py"
    sample.write_text(source, encoding="utf-8")
    # Use the repository's actual exclusions and thresholds. Only isolate source collection.
    measured = coverage.Coverage(
        config_file=str(CONFIGURATION), data_file=None, source=[str(tmp_path)]
    )
    measured.start()
    try:
        namespace = runpy.run_path(str(sample), run_name="coverage_configuration_sample")
        result = invoke(namespace)
    finally:
        measured.stop()
    _filename, statements, excluded, missing, _formatted = measured.analysis2(str(sample))
    return SimpleNamespace(
        statements=set(statements), excluded=set(excluded), missing=set(missing), result=result
    )


def test_real_configuration_measures_tuple_function_and_excludes_standalone_stubs(tmp_path):
    source = (
        "def combine(values: tuple[int, ...]) -> int:\n"
        "    total = sum(values)\n"
        "    return total\n"
        "\n"
        "def empty_api() -> None:\n"
        "    ...\n"
        "\n"
        "def commented_stub() -> None:\n"
        "    ...  # supplied by an implementation\n"
    )
    measured = _measure(tmp_path, source, lambda namespace: namespace["combine"]((2, 3)))
    assert measured.result == 5
    assert {1, 2, 3} <= measured.statements
    assert not {1, 2, 3} & measured.excluded
    assert not {1, 2, 3} & measured.missing
    assert {6, 9} <= measured.excluded
    assert not {6, 9} & measured.statements


@pytest.mark.parametrize(
    "message",
    [
        "Waiting...",
        "def __repr__",
        "raise AssertionError",
        "raise NotImplementedError",
        "if __name__ == '__main__':",
        "if TYPE_CHECKING:",
        "@abstractmethod",
        "@overload",
        "class Record(Protocol):",
        "pragma: no cover",
        "# pragma: no cover",
    ],
)
def test_exclusion_words_inside_runtime_strings_are_measured(tmp_path, message):
    source = f"def describe():\n    return {message!r}\n"
    measured = _measure(tmp_path, source, lambda namespace: namespace["describe"]())
    assert measured.result == message
    assert {1, 2} <= measured.statements
    assert not measured.excluded and not measured.missing


def test_repr_prefix_does_not_exclude_an_ordinary_function(tmp_path):
    source = "def __repr__details():\n    return 7\n"
    measured = _measure(tmp_path, source, lambda namespace: namespace["__repr__details"]())
    assert measured.result == 7
    assert {1, 2} <= measured.statements
    assert not measured.excluded and not measured.missing


@pytest.mark.parametrize("decorator", ["overloaded", "abstractmethod_cached"])
def test_decorator_prefix_does_not_exclude_runtime_function(tmp_path, decorator):
    source = (
        f"def {decorator}(function):\n"
        "    return function\n"
        "\n"
        f"@{decorator}\n"
        "def actual_operation():\n"
        "    return 7\n"
    )
    measured = _measure(tmp_path, source, lambda namespace: namespace["actual_operation"]())
    assert measured.result == 7
    assert {5, 6} <= measured.statements
    assert not measured.excluded and not measured.missing


@pytest.mark.parametrize("error", ["AssertionErrorForInput", "NotImplementedErrorForOperation"])
def test_error_name_prefix_does_not_exclude_runtime_exception(tmp_path, error):
    source = (
        f"class {error}(ValueError):\n"
        "    pass\n"
        "\n"
        "def reject():\n"
        f"    raise {error}('invalid input')\n"
    )

    def invoke(namespace):
        with pytest.raises(namespace[error], match="invalid input"):
            namespace["reject"]()

    measured = _measure(tmp_path, source, invoke)
    assert 5 in measured.statements
    assert not measured.excluded and not measured.missing


def test_intended_protocol_type_only_and_explicit_statement_exclusions_still_apply(tmp_path):
    source = (
        "from abc import ABC, abstractmethod\n"
        "from typing import TYPE_CHECKING, Protocol, overload\n"
        "\n"
        "class Record(Protocol):\n"
        "    def size(self) -> int:\n"
        "        ...\n"
        "\n"
        "if TYPE_CHECKING:\n"
        "    import unavailable_type_only_module\n"
        "\n"
        "class Representation:\n"
        "    def __repr__(self):\n"
        "        return 'representation'\n"
        "\n"
        "class AbstractOperation(ABC):\n"
        "    @abstractmethod\n"
        "    def run(self):\n"
        "        raise NotImplementedError\n"
        "\n"
        "@overload\n"
        "def choose(value: int) -> int:\n"
        "    ...\n"
        "\n"
        "def contract():\n"
        "    raise AssertionError('internal contract')\n"
        "\n"
        "def explicit_optout():  # pragma: no cover\n"
        "    return 99\n"
        "\n"
        "if __name__ == '__main__':\n"
        "    contract()\n"
    )
    measured = _measure(tmp_path, source, lambda _namespace: None)
    excluded_statements = {
        "class Record(Protocol):",
        "    def size(self) -> int:",
        "if TYPE_CHECKING:",
        "    import unavailable_type_only_module",
        "    def __repr__(self):",
        "        return 'representation'",
        "    @abstractmethod",
        "    def run(self):",
        "        raise NotImplementedError",
        "@overload",
        "def choose(value: int) -> int:",
        "    raise AssertionError('internal contract')",
        "def explicit_optout():  # pragma: no cover",
        "    return 99",
        "if __name__ == '__main__':",
        "    contract()",
    }
    for line, text in enumerate(source.splitlines(), 1):
        if text in excluded_statements:
            assert line in measured.excluded, text
            assert line not in measured.statements, text
