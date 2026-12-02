"""Reviewed native-body report views; raw collection never excludes native code.

The canonical pyproject configuration remains authoritative.  A temporary view
adds only AST-pinned, comment-token-validated foreign native function markers.
Neither source filtering nor a lower coverage threshold is permitted.
"""

from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import io
import json
import platform
import re
import stat
import sys
import tokenize
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from coverage import Coverage, CoverageData

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = "scripts/ci/native_coverage.json"
MARKER = "mutaui-native-body:"
TARGETS = {
    "windows-x64": ("win32", "x86_64"),
    "linux-x64": ("linux", "x86_64"),
    "macos-arm64": ("darwin", "arm64"),
    "macos-x64": ("darwin", "x86_64"),
}
COMBINED_MINIMUM = 0.95


def read_regular(path: Path, *, limit: int = 64 * 1024 * 1024) -> bytes:
    """Bound evidence reads and reject links/devices, including Windows reparses."""
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & 0x400
        or info.st_size > limit
    ):
        raise ValueError(f"Unsafe or oversized evidence file: {path}")
    content = path.read_bytes()
    if len(content) > limit:
        raise ValueError(f"Evidence file grew beyond its limit: {path}")
    return content


def sha256(path: Path) -> str:
    return hashlib.sha256(read_regular(path)).hexdigest()


def branch_minimum(target: str) -> float:
    return 0.95 if TARGETS[target][0] == "win32" else 0.948


def runtime_target() -> str:
    machine = platform.machine().lower()
    machine = {"amd64": "x86_64", "aarch64": "arm64"}.get(machine, machine)
    for target, identity in TARGETS.items():
        if identity == (sys.platform, machine):
            return target
    raise ValueError(f"Unsupported native coverage target: {sys.platform}/{machine}")


def safe_relative(value: str) -> str:
    path = PurePosixPath(value.replace("\\", "/"))
    if (
        path.is_absolute()
        or not path.parts
        or any(part in {".", ".."} or ":" in part for part in path.parts)
        or str(path) != value.replace("\\", "/")
    ):
        raise ValueError(f"Noncanonical source path: {value!r}")
    return str(path)


def _definitions(tree: ast.AST, prefix: str = "") -> list[tuple[str, ast.AST]]:
    found: list[tuple[str, ast.AST]] = []
    for child in ast.iter_child_nodes(tree):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = f"{prefix}.{child.name}" if prefix else child.name
            found.append((name, child))
            found.extend(_definitions(child, name))
        else:
            found.extend(_definitions(child, prefix))
    return found


def function_digest(node: ast.AST) -> str:
    return hashlib.sha256(ast.dump(node, include_attributes=False).encode()).hexdigest()


@dataclass(frozen=True)
class Policy:
    root: Path
    config: dict[str, Any]
    sources: dict[str, str]
    bodies: tuple[dict[str, Any], ...]
    inputs: dict[str, str]

    @classmethod
    def load(cls, root: Path = ROOT) -> Policy:
        root = root.resolve()
        config = tomllib.loads(read_regular(root / "pyproject.toml").decode())["tool"]["coverage"]
        run, report = config["run"], config["report"]
        if run.get("branch") is not True or report.get("fail_under") != 95:
            raise ValueError("Canonical coverage requires branches and fail_under = 95")
        if any(section.get(key) for section in (run, report) for key in ("include", "omit")):
            raise ValueError("Coverage source/report filtering is forbidden")
        if run.get("dynamic_context") or report.get("contexts"):
            raise ValueError("Coverage context filtering is forbidden")
        if any(
            MARKER in rule
            for rule in report.get("exclude_lines", []) + report.get("exclude_also", [])
        ):
            raise ValueError("Canonical coverage must not exclude native markers")
        sources: dict[str, str] = {}
        for module in run["source"]:
            fragment = Path(*module.split("."))
            candidates = [root / fragment, root / "src" / fragment]
            selected = [p for p in candidates if p.is_dir() or p.with_suffix(".py").is_file()]
            if len(selected) != 1:
                raise ValueError(f"Cannot resolve unique canonical source: {module}")
            base = selected[0]
            files = sorted(base.rglob("*.py")) if base.is_dir() else [base.with_suffix(".py")]
            for path in files:
                relative = path.relative_to(root).as_posix()
                if path.resolve() != root / relative:
                    raise ValueError(f"Symlink in measured source: {relative}")
                sources[relative] = sha256(path)
        if not sources:
            raise ValueError("Canonical coverage source inventory is empty")
        manifest = json.loads(read_regular(root / MANIFEST, limit=1024 * 1024))
        if (
            not isinstance(manifest, dict)
            or set(manifest) != {"schema", "bodies"}
            or type(manifest["schema"]) is not int
            or manifest["schema"] != 1
            or not isinstance(manifest["bodies"], list)
        ):
            raise ValueError("Invalid native coverage manifest schema")
        bodies = tuple(manifest["bodies"])
        _validate_bodies(root, sources, bodies)
        inputs = {name: sha256(root / name) for name in ("pyproject.toml", "uv.lock", MANIFEST)}
        return cls(root, config, dict(sorted(sources.items())), bodies, inputs)

    def excluded_ids(self, target: str) -> list[str]:
        native_platform = TARGETS[target][0]
        return sorted(
            body["id"] for body in self.bodies if native_platform not in body["platforms"]
        )

    def view(self, target: str, *, data_file: Path, context: str) -> dict[str, Any]:
        config = copy.deepcopy(self.config)
        config["run"].update(
            data_file=str(data_file.resolve()), relative_files=True, context=context
        )
        config["report"]["exclude_also"] = config["report"].get("exclude_also", []) + [
            rf"^.*:\s*# {MARKER} {re.escape(identifier)}\s*$"
            for identifier in self.excluded_ids(target)
        ]
        return config

    def write_view(self, target: str, path: Path, *, data_file: Path, context: str) -> None:
        config = self.view(target, data_file=data_file, context=context)
        lines: list[str] = []
        for section, values in config.items():
            lines.append(f"[tool.coverage.{section}]")
            for key, value in values.items():
                lines.append(f"{key} = {json.dumps(value, ensure_ascii=True)}")
            lines.append("")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines), encoding="utf-8")

    def verify_view(self, target: str, path: Path, *, context: str) -> None:
        actual = tomllib.loads(read_regular(path, limit=1024 * 1024).decode())["tool"]["coverage"]
        # The original absolute data path differs between CI hosts. It is metadata,
        # never a path that the verifier opens. All other settings must match.
        data_file = actual.get("run", {}).get("data_file")
        if not isinstance(data_file, str) or not data_file:
            raise ValueError("Derived coverage configuration lacks its raw data file")
        expected = self.view(target, data_file=Path("unused"), context=context)
        expected["run"]["data_file"] = data_file
        if actual != expected:
            raise ValueError("Derived coverage configuration differs from the reviewed policy")


def _validate_bodies(
    root: Path, sources: dict[str, str], bodies: tuple[dict[str, Any], ...]
) -> None:
    entries: dict[str, dict[str, Any]] = {}
    fields = {"id", "path", "qualname", "platforms", "ast_sha256", "reason"}
    for body in bodies:
        if not isinstance(body, dict) or set(body) != fields:
            raise ValueError("Native body fields must match the reviewed schema")
        identifier = body["id"]
        if not isinstance(identifier, str) or not re.fullmatch(
            r"[a-z0-9][a-z0-9._-]{1,96}", identifier
        ):
            raise ValueError("Invalid native marker ID")
        if identifier in entries:
            raise ValueError("Duplicate native marker ID")
        if safe_relative(body["path"]) not in sources:
            raise ValueError("Native body is outside canonical measured sources")
        platforms = body["platforms"]
        if (
            not isinstance(platforms, list)
            or not platforms
            or any(p not in {"win32", "linux", "darwin"} for p in platforms)
            or len(set(platforms)) != len(platforms)
            or not isinstance(body["reason"], str)
            or not body["reason"].strip()
        ):
            raise ValueError("Invalid native body platform or review reason")
        entries[identifier] = body
    seen: set[str] = set()
    for relative in sources:
        source = read_regular(root / relative).decode("utf-8")
        if MARKER not in source:
            continue
        lines = source.splitlines()
        definitions = _definitions(ast.parse(source))
        comments = [
            token
            for token in tokenize.generate_tokens(io.StringIO(source).readline)
            if token.type == tokenize.COMMENT and MARKER in token.string
        ]
        if source.count(MARKER) != len(comments):
            raise ValueError("Native marker appears outside a comment token")
        for token in comments:
            match = re.fullmatch(r"# mutaui-native-body: ([a-z0-9][a-z0-9._-]{1,96})", token.string)
            if not match or match[1] not in entries or match[1] in seen:
                raise ValueError("Unknown, malformed or repeated native marker")
            body = entries[match[1]]
            candidates = [
                (name, node)
                for name, node in definitions
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.lineno <= token.start[0] < node.body[0].lineno
                and lines[token.start[0] - 1][: token.start[1]].rstrip().endswith(":")
            ]
            if len(candidates) != 1:
                raise ValueError("Native marker must be attached to one function header")
            name, node = candidates[0]
            if (
                body["path"] != relative
                or body["qualname"] != name
                or body["ast_sha256"] != function_digest(node)
            ):
                raise ValueError(f"Native body changed without manifest review: {match[1]}")
            seen.add(match[1])
    if seen != set(entries):
        raise ValueError("Native manifest references missing source markers")


@dataclass(frozen=True)
class Metrics:
    lines_covered: int
    lines_valid: int
    branches_covered: int
    branches_valid: int

    @property
    def combined(self) -> float:
        return (self.lines_covered + self.branches_covered) / (
            self.lines_valid + self.branches_valid
        )

    @property
    def branch(self) -> float:
        return self.branches_covered / self.branches_valid

    @classmethod
    def read(cls, path: Path) -> Metrics:
        element = ET.fromstring(read_regular(path))
        values = [
            int(element.attrib[key])
            for key in (
                "lines-covered",
                "lines-valid",
                "branches-covered",
                "branches-valid",
            )
        ]
        value = cls(*values)
        if not (
            0 <= value.lines_covered <= value.lines_valid
            and 0 <= value.branches_covered <= value.branches_valid
        ):
            raise ValueError("Coverage report has invalid counters")
        if not value.lines_valid or not value.branches_valid:
            raise ValueError("Coverage report lacks executable lines or branches")
        return value

    def require(self, branch_rate: float) -> None:
        if self.combined < COMBINED_MINIMUM or self.branch < branch_rate:
            raise ValueError(
                f"Coverage gates unmet: combined {self.combined:.4%} (required 95%), "
                f"branches {self.branch:.4%} (required {branch_rate:.2%})"
            )


def load_raw(path: Path, policy: Policy, *, context: str | None = None) -> CoverageData:
    read_regular(path)
    data = CoverageData(basename=str(path))
    data.read()
    files = data.measured_files()
    if not data.has_arcs() or not files:
        raise ValueError("Raw coverage must contain measured branch arcs")
    if context is not None and data.measured_contexts() != {context}:
        raise ValueError("Raw coverage context does not match native evidence identity")
    for filename in files:
        if safe_relative(filename) not in policy.sources or data.file_tracer(filename):
            raise ValueError(f"Unexpected measured source or tracer: {filename}")
    return data


def report_raw(
    data: CoverageData,
    policy: Policy,
    output: Path,
    *,
    target: str | None = None,
) -> Metrics:
    """Reanalyse real arcs against this checkout; target=None is canonical/raw."""
    coverage = Coverage(config_file=str(policy.root / "pyproject.toml"), data_file=None)
    if target is not None:
        extra = policy.view(target, data_file=Path("unused"), context="unused")["report"][
            "exclude_also"
        ]
        for pattern in extra:
            coverage.exclude(pattern)
    coverage.get_data().update(data, map_path=lambda name: str(policy.root / safe_relative(name)))
    coverage.get_data().touch_files([str(policy.root / name) for name in policy.sources])
    output.parent.mkdir(parents=True, exist_ok=True)
    coverage.xml_report(
        morfs=[str(policy.root / name) for name in policy.sources], outfile=str(output)
    )
    return Metrics.read(output)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Diagnostic views of raw coverage; never certifies CI"
    )
    parser.add_argument("raw_data", type=Path)
    parser.add_argument("--target", choices=TARGETS, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    policy = Policy.load()
    metrics = report_raw(load_raw(args.raw_data, policy), policy, args.output, target=args.target)
    print(
        json.dumps(
            {
                "scope": "diagnostic-only",
                "target": args.target,
                "excluded_native_ids": policy.excluded_ids(args.target),
                **asdict(metrics),
                "combined": metrics.combined,
                "branch": metrics.branch,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
