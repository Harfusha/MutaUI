import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from mutaui.projects.native_project import load_native_project
from mutaui.projects.project_actions import execute_project_action, plan_project_action
from mutaui.projects.project_execution import (
    ProjectExecutionError,
    ProjectExecutionLease,
    pending_project_executions,
    project_lock_path,
    read_project_identifier,
    recover_project_execution,
)
from tests.test_project_actions import (
    PROJECT_ID,
    PROJECT_TEXT,
    FakeExecutor,
    approved_action_arguments,
)


def test_execution_uses_reviewed_bytes_when_source_changes_at_command_boundary(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    plan = plan_project_action(load_native_project(path), "start")
    changed = PROJECT_TEXT.replace("docker compose up -d", "unapproved shell command")

    class EditingExecutor(FakeExecutor):
        def run(self, argv, **kwargs):
            if tuple(argv[:2]) == ("project", "start") and "--help" not in argv:
                path.write_text(changed, encoding="utf-8")
                approved = Path(argv[-1])
                assert approved != path
                assert approved.parent == path.parent
                assert approved.read_text(encoding="utf-8") == PROJECT_TEXT
            return super().run(argv, **kwargs)

    receipt = execute_project_action(
        plan,
        EditingExecutor(),
        consent=True,
        shell_consent=True,
        audit_path=tmp_path / "audit.jsonl",
        **approved_action_arguments(plan),
    )
    assert receipt.verified
    assert path.read_text(encoding="utf-8") == changed
    assert read_project_identifier(path) == PROJECT_ID
    assert not list(tmp_path.glob(".mutaui-approved-*"))
    assert not pending_project_executions(path)


def test_interrupted_action_keeps_evidence_and_recovers_without_rerunning_hook(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    with (
        pytest.raises(RuntimeError, match="lost reply"),
        ProjectExecutionLease(path, path.read_bytes(), None, "start") as lease,
    ):
        lease.command(("project", "start", "--project-file", str(path)))
        project_lock_path(lease.snapshot).write_text(PROJECT_ID, encoding="ascii")
        raise RuntimeError("lost reply")
    assert read_project_identifier(path) == PROJECT_ID
    assert len(pending_project_executions(path)) == 1
    with pytest.raises(ValueError, match="consent"):
        recover_project_execution(path, consent=False)
    assert recover_project_execution(path, consent=True) == 1
    assert not pending_project_executions(path)
    assert read_project_identifier(path) == PROJECT_ID
    assert path.read_text(encoding="utf-8") == PROJECT_TEXT


def test_project_lock_blocks_a_real_competing_native_lock_process(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text("sync: {}\n", encoding="utf-8")
    with ProjectExecutionLease(path, path.read_bytes(), None, "start"):
        with ThreadPoolExecutor(max_workers=1) as pool:
            # A preview on the UI thread must not open/close the same inode:
            # POSIX would silently release the worker's process-owned lock.
            future = pool.submit(read_project_identifier, path)
            with pytest.raises(ProjectExecutionError, match="already running"):
                future.result(timeout=5)
        program = (
            "import msvcrt,sys; f=open(sys.argv[1], 'r+'); msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)"
            if sys.platform == "win32"
            else "import fcntl,sys; f=open(sys.argv[1], 'r+'); fcntl.lockf(f, fcntl.LOCK_EX | fcntl.LOCK_NB)"
        )
        result = subprocess.run(
            [sys.executable, "-c", program, str(project_lock_path(path))],
            capture_output=True,
            timeout=5,
        )
        assert result.returncode != 0
        assert b"Error" in result.stderr


def test_recovery_after_process_death_preserves_native_identity(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text("sync: {}\n", encoding="utf-8")
    program = """
import os,sys
from pathlib import Path
from mutaui.projects.project_execution import ProjectExecutionLease, project_lock_path
path=Path(sys.argv[1])
lease=ProjectExecutionLease(path,path.read_bytes(),None,'start')
lease.__enter__()
lease.command(('project','start','--project-file',str(path)))
project_lock_path(lease.snapshot).write_text('proj_'+'a'*43,encoding='ascii')
os._exit(23)
"""
    environment = dict(os.environ, PYTHONPATH=str(Path.cwd() / "src"))
    result = subprocess.run(
        [sys.executable, "-c", program, str(path)], env=environment, capture_output=True, timeout=10
    )
    assert result.returncode == 23, result.stderr
    assert read_project_identifier(path) is None
    assert recover_project_execution(path, consent=True) == 1
    assert read_project_identifier(path) == PROJECT_ID
    assert not pending_project_executions(path)


def test_recovery_refuses_a_project_restarted_outside_mutaui(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text("sync: {}\n", encoding="utf-8")
    with (
        pytest.raises(RuntimeError),
        ProjectExecutionLease(path, path.read_bytes(), None, "start") as lease,
    ):
        lease.command(("project", "start", "--project-file", str(path)))
        project_lock_path(lease.snapshot).write_text(PROJECT_ID, encoding="ascii")
        raise RuntimeError("interruption")
    rival = "proj_" + "b" * 43
    project_lock_path(path).write_text(rival, encoding="ascii")
    with pytest.raises(ProjectExecutionError, match="changed after interruption"):
        recover_project_execution(path, consent=True)
    assert read_project_identifier(path) == rival
    assert len(pending_project_executions(path)) == 1


def test_recovery_refuses_forged_snapshot_path(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text("sync: {}\n", encoding="utf-8")
    with pytest.raises(RuntimeError), ProjectExecutionLease(path, path.read_bytes(), None, "start"):
        raise RuntimeError("no action")
    assert not pending_project_executions(path)
    receipt = tmp_path / (".mutaui-project-action-" + "a" * 32 + ".json")
    victim = tmp_path / "keep.txt"
    victim.write_text("unrelated", encoding="utf-8")
    receipt.write_text(
        json.dumps({"schema_version": 1, "source_path": str(path), "snapshot_name": "keep.txt"}),
        encoding="utf-8",
    )
    with pytest.raises(ProjectExecutionError, match="invalid snapshot path"):
        recover_project_execution(path, consent=True)
    assert victim.read_text(encoding="utf-8") == "unrelated"


def test_changed_native_project_id_is_rejected_before_action(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text("sync: {}\n", encoding="utf-8")
    project_lock_path(path).write_text(PROJECT_ID, encoding="ascii")
    with (
        pytest.raises(ProjectExecutionError, match="identity changed"),
        ProjectExecutionLease(path, path.read_bytes(), None, "start"),
    ):
        pytest.fail("must reject before native action")
    assert read_project_identifier(path) == PROJECT_ID
