import json

import pytest

from mutaui.services.conflict_inspector import ConflictRecord
from mutaui.services.conflict_recommendations import (
    ConflictChoiceRule,
    ConflictRecommendationPolicy,
    RecommendationPolicyError,
    load_recommendation_policy,
    recommend_conflict_choice,
    save_recommendation_policy,
)


def _record(path="src/data.db"):
    return ConflictRecord("sync-exact", "Project", path, (), (), native_digest="d1")


def test_recommendations_require_policy_opt_in_and_exact_path_rule():
    disabled_policy = ConflictRecommendationPolicy(
        (ConflictChoiceRule("keep-alpha-db", "src/data.db", "alpha", "Operator-owned DB"),)
    )
    assert recommend_conflict_choice(_record(), disabled_policy) is None

    policy = ConflictRecommendationPolicy(
        (ConflictChoiceRule("keep-alpha-db", "src/data.db", "alpha", "Operator-owned DB"),),
        enabled=True,
    )

    suggestion = recommend_conflict_choice(_record(), policy)
    assert suggestion is not None
    assert suggestion.preferred_side == "alpha"
    assert suggestion.rule_id == "keep-alpha-db"
    assert not suggestion.automatic
    assert suggestion.requires_manual_confirmation
    assert recommend_conflict_choice(_record("src/other.db"), policy, enabled=True) is None
    assert recommend_conflict_choice(_record(), policy, enabled=False) is None
    assert recommend_conflict_choice(_record("(path unavailable)"), policy, enabled=True) is None


def test_recommendation_policy_store_defaults_disabled_and_round_trips(tmp_path):
    path = tmp_path / "conflict-recommendations.json"
    assert load_recommendation_policy(path) == ConflictRecommendationPolicy(())

    policy = ConflictRecommendationPolicy(
        (ConflictChoiceRule("keep-alpha-db", "src/data.db", "alpha", "Operator-owned DB"),),
        enabled=True,
    )
    save_recommendation_policy(path, policy)

    assert load_recommendation_policy(path) == policy


@pytest.mark.parametrize(
    "payload",
    [b"{", b'{"schema_version":999,"enabled":false,"rules":[]}'],
)
def test_recommendation_policy_store_rejects_invalid_documents_without_rewriting(tmp_path, payload):
    path = tmp_path / "conflict-recommendations.json"
    path.write_bytes(payload)

    with pytest.raises(RecommendationPolicyError):
        load_recommendation_policy(path)

    assert path.read_bytes() == payload
    with pytest.raises(RecommendationPolicyError):
        save_recommendation_policy(path, ConflictRecommendationPolicy(()))
    assert path.read_bytes() == payload


def test_recommendation_policy_rejects_duplicate_json_fields_and_nontext_rules(tmp_path):
    path = tmp_path / "conflict-recommendations.json"
    path.write_text(
        '{"schema_version":1,"schema_version":1,"enabled":false,"rules":[]}',
        encoding="utf-8",
    )
    with pytest.raises(RecommendationPolicyError, match="duplicate fields"):
        load_recommendation_policy(path)

    path.write_text(
        '{"schema_version":1,"enabled":true,"rules":[{"rule_id":"r1",'
        '"exact_relative_path":"src/file","preferred_side":"alpha",'
        '"explanation":3}]}',
        encoding="utf-8",
    )
    with pytest.raises(RecommendationPolicyError, match="must be text"):
        load_recommendation_policy(path)


@pytest.mark.parametrize("path", ["../secret", "/etc/passwd", "**/*.db", "src\\..\\x", ""])
def test_recommendation_rules_reject_broad_or_traversing_paths(path):
    with pytest.raises(RecommendationPolicyError):
        ConflictRecommendationPolicy((ConflictChoiceRule("rule", path, "beta", "reason"),))


def test_recommendation_rules_reject_ambiguous_duplicate_paths_and_excessive_count():
    rule = ConflictChoiceRule("r1", "src/file", "alpha", "reason")
    with pytest.raises(RecommendationPolicyError, match="same exact path"):
        ConflictRecommendationPolicy(
            (rule, ConflictChoiceRule("r2", "src/file", "beta", "other reason"))
        )
    with pytest.raises(RecommendationPolicyError, match="rule count"):
        ConflictRecommendationPolicy(
            tuple(ConflictChoiceRule(f"r{i}", f"path/{i}", "alpha", "reason") for i in range(21))
        )


@pytest.mark.parametrize(
    "payload",
    [
        b"\xff",
        b'{"schema_version":1,"schema_version":1,"enabled":false,"rules":[]}',
        b'{"schema_version":1,"enabled":false,"rules":{},"extra":0}',
        b'{"schema_version":1,"enabled":false,"rules":[{}]}',
    ],
)
def test_recommendation_policy_rejects_encoding_duplicate_and_shape_errors(tmp_path, payload):
    path = tmp_path / "policy.json"
    path.write_bytes(payload)

    with pytest.raises(RecommendationPolicyError):
        load_recommendation_policy(path)


def test_recommendation_policy_save_refuses_wrong_type_missing_directory_and_oversize(tmp_path):
    with pytest.raises(RecommendationPolicyError, match="validated recommendation policy"):
        save_recommendation_policy(tmp_path / "policy.json", object())

    missing = tmp_path / "missing" / "policy.json"
    with pytest.raises(RecommendationPolicyError, match="directory is unavailable"):
        save_recommendation_policy(missing, ConflictRecommendationPolicy(()))

    oversized = ConflictRecommendationPolicy(
        (ConflictChoiceRule("large", "data.bin", "alpha", "x" * (2 * 1024 * 1024)),)
    )
    with pytest.raises(RecommendationPolicyError, match="size limit"):
        save_recommendation_policy(tmp_path / "large.json", oversized)


def test_recommendation_policy_save_and_load_refuse_symlinks(tmp_path, monkeypatch):
    path = tmp_path / "policy.json"
    original_is_symlink = type(path).is_symlink

    def is_symlink(candidate):
        return candidate == path or original_is_symlink(candidate)

    monkeypatch.setattr(type(path), "is_symlink", is_symlink)
    with pytest.raises(RecommendationPolicyError, match="symbolic link"):
        load_recommendation_policy(path)

    with pytest.raises(RecommendationPolicyError, match="symbolic link"):
        save_recommendation_policy(path, ConflictRecommendationPolicy(()))


def test_recommendation_policy_save_refuses_symlink_created_before_replace(tmp_path, monkeypatch):
    import mutaui.services.conflict_recommendations as recommendations

    path = tmp_path / "policy.json"
    original_is_symlink = type(path).is_symlink
    original_mkstemp = recommendations.tempfile.mkstemp
    stage_started = False
    final_checks = 0

    def observe_stage(**kwargs):
        nonlocal stage_started
        result = original_mkstemp(**kwargs)
        stage_started = True
        return result

    def create_link_at_replace(candidate):
        nonlocal final_checks
        if candidate == path and stage_started:
            final_checks += 1
            return True
        return original_is_symlink(candidate)

    monkeypatch.setattr(recommendations.tempfile, "mkstemp", observe_stage)
    monkeypatch.setattr(type(path), "is_symlink", create_link_at_replace)
    with pytest.raises(RecommendationPolicyError, match="symbolic link"):
        save_recommendation_policy(path, ConflictRecommendationPolicy(()))

    assert stage_started and final_checks >= 1
    assert not path.exists()
    # The standard cross-process profile lock may remain; no policy/temp file may remain.
    assert all(item.name == ".mutaui-profile.lock" for item in tmp_path.iterdir())


def test_recommendation_policy_rejects_unreadable_store_and_nonobject_rule(tmp_path):
    with pytest.raises(RecommendationPolicyError, match="cannot be read"):
        load_recommendation_policy(tmp_path)

    path = tmp_path / "policy.json"
    path.write_text('{"schema_version":1,"enabled":true,"rules":[null]}', encoding="utf-8")
    with pytest.raises(RecommendationPolicyError, match="rule schema"):
        load_recommendation_policy(path)

    with pytest.raises(RecommendationPolicyError, match="unique short identifiers"):
        ConflictRecommendationPolicy(
            (
                ConflictChoiceRule("same", "src/one", "alpha", "reason"),
                ConflictChoiceRule("same", "src/two", "beta", "reason"),
            )
        )


def test_recommendation_policy_rejects_oversized_file(tmp_path):
    path = tmp_path / "policy.json"
    path.write_bytes(b" " * (2 * 1024 * 1024))
    with pytest.raises(RecommendationPolicyError, match="size limit"):
        load_recommendation_policy(path)


@pytest.mark.parametrize("side,reason", [("gamma", "clear reason"), ("alpha", "  ")])
def test_recommendation_policy_rejects_invalid_choice_or_blank_reason(tmp_path, side, reason):
    path = tmp_path / "policy.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "enabled": True,
                "rules": [
                    {
                        "rule_id": "r1",
                        "exact_relative_path": "src/file",
                        "preferred_side": side,
                        "explanation": reason,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(RecommendationPolicyError, match="preferred side"):
        load_recommendation_policy(path)


@pytest.mark.parametrize("rules,enabled", [((), 1), ([], False)])
def test_recommendation_policy_requires_explicit_state_types(rules, enabled):
    with pytest.raises(RecommendationPolicyError, match="explicit"):
        ConflictRecommendationPolicy(rules, enabled=enabled)


def _synthetic_advice(name):
    return ConflictRecommendationPolicy(
        (ConflictChoiceRule(name, "src/main.py", "alpha", "Synthetic review"),), enabled=True
    )


def _advice_bytes(policy):
    return json.dumps({
        "schema_version": 1, "enabled": policy.enabled,
        "rules": [{"rule_id": r.rule_id, "exact_relative_path": r.exact_relative_path,
                   "preferred_side": r.preferred_side, "explanation": r.explanation}
                  for r in policy.rules],
    }).encode("utf-8")


class _MemoryAdvice:
    def __init__(self, monkeypatch, raw, *, foreign_on_stage=None, link_on_stage=False):
        from contextlib import nullcontext
        from types import SimpleNamespace
        import mutaui.services.conflict_recommendations as recommendations

        self.raw = raw
        self.foreign_on_stage = foreign_on_stage
        self.link_on_stage = link_on_stage
        self.reads = 0
        self.unbounded_reads = 0
        self.writes = 0
        self.staged = 0
        self.pending = b""
        self.path = "synthetic-policy"

        class MemoryPath:
            def __init__(inner, value):
                inner.value = value.value if isinstance(value, MemoryPath) else str(value)

            @property
            def parent(inner):
                return MemoryPath("synthetic-dir")

            def is_symlink(inner):
                return inner.value == self.path and self.link_on_stage and self.staged > 0

            def is_dir(inner):
                return True

            def exists(inner):
                return self.raw is not None

            def read_bytes(inner):
                self.unbounded_reads += 1
                if self.raw is None:
                    raise FileNotFoundError
                return self.raw

            def unlink(inner, **_kwargs):
                pass

        def read(path, *, limit):
            assert path.value == self.path and limit == recommendations.MAX_POLICY_BYTES
            self.reads += 1
            if self.raw is not None and len(self.raw) > limit:
                raise recommendations.FileSizeLimitError("size limit")
            return self.raw

        def stage(**_kwargs):
            self.staged += 1
            if self.foreign_on_stage is not None:
                self.raw = self.foreign_on_stage
            return 0, "synthetic-tmp"

        class Stream:
            def __enter__(inner):
                return inner

            def __exit__(inner, *_args):
                pass

            def write(inner, text):
                self.pending = text.encode("utf-8")

            def flush(inner):
                pass

            def fileno(inner):
                return 0

        def replace(_source, target):
            assert target.value == self.path
            self.writes += 1
            self.raw = self.pending

        monkeypatch.setattr(recommendations, "Path", MemoryPath)
        monkeypatch.setattr(recommendations, "tempfile", SimpleNamespace(mkstemp=stage))
        monkeypatch.setattr(recommendations, "os", SimpleNamespace(
            fdopen=lambda *_args, **_kwargs: Stream(), fsync=lambda _fd: None, replace=replace,
        ))
        # Existing source didn't import these helpers; raising=False lets the
        # exact old source run against the same fake transport.
        monkeypatch.setattr(recommendations, "read_private_bytes", read, raising=False)
        monkeypatch.setattr(recommendations, "profile_lock", lambda _path: nullcontext(), raising=False)


def test_advice_snapshot_is_one_bounded_read_and_missing_is_explicit(monkeypatch):
    import mutaui.services.conflict_recommendations as recommendations

    policy = _synthetic_advice("one")
    raw = _advice_bytes(policy)
    memory = _MemoryAdvice(monkeypatch, raw)
    loaded, expected = recommendations.load_recommendation_policy_snapshot(memory.path)
    assert loaded == policy and expected == raw
    assert memory.reads == 1 and memory.unbounded_reads == 0
    assert load_recommendation_policy(memory.path) == policy
    memory.raw = None
    empty, expected = recommendations.load_recommendation_policy_snapshot(memory.path)
    assert empty == ConflictRecommendationPolicy(()) and expected is None
    assert memory.reads == 3 and memory.unbounded_reads == 0


def test_advice_review_generation_blocks_changed_and_newly_created_policy(monkeypatch):
    import mutaui.services.conflict_recommendations as recommendations

    a, b = _advice_bytes(_synthetic_advice("old")), _advice_bytes(_synthetic_advice("foreign"))
    for initial in (a, None):
        memory = _MemoryAdvice(monkeypatch, initial)
        _, expected = recommendations.load_recommendation_policy_snapshot(memory.path)
        memory.raw = b
        with pytest.raises(RecommendationPolicyError, match="changed since review"):
            save_recommendation_policy(memory.path, _synthetic_advice("draft"), expected)
        assert memory.raw == b and memory.writes == 0 and memory.staged == 0


def test_advice_public_save_rechecks_even_without_reviewed_source(monkeypatch):
    a, b = _advice_bytes(_synthetic_advice("old")), _advice_bytes(_synthetic_advice("foreign"))
    memory = _MemoryAdvice(monkeypatch, a, foreign_on_stage=b)
    with pytest.raises(RecommendationPolicyError, match="changed during save"):
        save_recommendation_policy(memory.path, _synthetic_advice("candidate"))
    assert memory.raw == b and memory.writes == 0 and memory.staged == 1


def test_advice_reviewed_current_save_and_public_save_keep_valid_roundtrip(monkeypatch):
    import mutaui.services.conflict_recommendations as recommendations

    a = _advice_bytes(_synthetic_advice("old"))
    memory = _MemoryAdvice(monkeypatch, a)
    _, expected = recommendations.load_recommendation_policy_snapshot(memory.path)
    candidate = _synthetic_advice("candidate")
    save_recommendation_policy(memory.path, candidate, expected)
    assert memory.writes == 1 and memory.reads == 3
    assert load_recommendation_policy(memory.path) == candidate
    direct = _synthetic_advice("direct")
    save_recommendation_policy(memory.path, direct)
    assert memory.writes == 2 and load_recommendation_policy(memory.path) == direct
    assert memory.unbounded_reads == 0


def test_advice_size_limit_is_enforced_by_bounded_reader(monkeypatch):
    import mutaui.services.conflict_recommendations as recommendations

    memory = _MemoryAdvice(monkeypatch, b" " * (recommendations.MAX_POLICY_BYTES + 1))
    with pytest.raises(RecommendationPolicyError, match="size limit"):
        load_recommendation_policy(memory.path)
    assert memory.reads == 1 and memory.unbounded_reads == 0 and memory.writes == 0


def _manage_advice_method(namespace, source=None):
    import ast
    from pathlib import Path

    if source is None:
        source = (Path(__file__).resolve().parents[1] / "src/mutaui/ui/conflict_inspector_dialog.py").read_text(
            encoding="utf-8"
        )
    method = next(node for node in ast.walk(ast.parse(source))
                  if isinstance(node, ast.FunctionDef) and node.name == "_manage_recommendations")
    exec(compile(ast.Module(body=[method], type_ignores=[]), "<actual advice UI method>", "exec"), namespace)
    return namespace["_manage_recommendations"]


def test_advice_actual_editor_callback_refuses_concurrent_valid_change_and_preserves_draft(monkeypatch):
    from types import SimpleNamespace
    import mutaui.services.conflict_recommendations as recommendations

    old, foreign, draft = (_synthetic_advice(name) for name in ("old", "foreign", "draft"))
    memory = _MemoryAdvice(monkeypatch, _advice_bytes(old))
    opened = []

    class Dialog:
        def __init__(self, policy, _parent, *, save_policy):
            self.reviewed = policy
            self.policy = draft
            self.save = save_policy
            self.error = None
            opened.append(self)

        def exec(self):
            memory.raw = _advice_bytes(foreign)
            try:
                self.save(self.policy)
            except RecommendationPolicyError as exc:
                self.error = str(exc)
                return 0
            return 1

    parent = SimpleNamespace(_recommendation_path=memory.path, _recommendation_policy=old,
                             _recommendation_load_error=None, _update_recommendation_status=lambda: None,
                             _show_details=lambda: None)
    ns = dict(ConflictRecommendationsDialog=Dialog, ConflictRecommendationPolicy=ConflictRecommendationPolicy,
              RecommendationPolicyError=RecommendationPolicyError,
              load_recommendation_policy_snapshot=getattr(recommendations, "load_recommendation_policy_snapshot", None),
              save_recommendation_policy=save_recommendation_policy,
              QDialog=SimpleNamespace(DialogCode=SimpleNamespace(Accepted=1)),
              QMessageBox=SimpleNamespace(warning=lambda *_args: None), _text=lambda value: value)
    _manage_advice_method(ns)(parent)
    assert opened[0].reviewed == old and opened[0].policy == draft
    assert memory.raw == _advice_bytes(foreign) and memory.writes == 0
    assert opened[0].error is not None and "changed since review" in opened[0].error
    assert parent._recommendation_policy == old


def test_advice_actual_editor_opens_current_disk_policy_before_review(monkeypatch):
    from types import SimpleNamespace
    import mutaui.services.conflict_recommendations as recommendations

    old, current = _synthetic_advice("old"), _synthetic_advice("current")
    memory = _MemoryAdvice(monkeypatch, _advice_bytes(current))
    reviewed, refreshed = [], []

    class Dialog:
        def __init__(self, policy, _parent, *, save_policy):
            reviewed.append(policy)

        def exec(self):
            return 0

    parent = SimpleNamespace(_recommendation_path=memory.path, _recommendation_policy=old,
                             _recommendation_load_error=None,
                             _update_recommendation_status=lambda: refreshed.append("status"),
                             _show_details=lambda: refreshed.append("details"))
    ns = dict(ConflictRecommendationsDialog=Dialog, ConflictRecommendationPolicy=ConflictRecommendationPolicy,
              RecommendationPolicyError=RecommendationPolicyError,
              load_recommendation_policy_snapshot=getattr(recommendations, "load_recommendation_policy_snapshot", None),
              save_recommendation_policy=save_recommendation_policy,
              QDialog=SimpleNamespace(DialogCode=SimpleNamespace(Accepted=1)),
              QMessageBox=SimpleNamespace(warning=lambda *_args: None), _text=lambda value: value)
    _manage_advice_method(ns)(parent)
    assert reviewed == [current] and parent._recommendation_policy == current
    assert refreshed == ["status", "details"] and memory.writes == 0


def test_advice_existing_final_symlink_and_corrupt_file_guard_keep_policy_unchanged(monkeypatch):
    a = _advice_bytes(_synthetic_advice("old"))
    memory = _MemoryAdvice(monkeypatch, a, link_on_stage=True)
    with pytest.raises(RecommendationPolicyError, match="symbolic link"):
        save_recommendation_policy(memory.path, _synthetic_advice("draft"))
    assert memory.raw == a and memory.writes == 0
    memory = _MemoryAdvice(monkeypatch, b"{")
    with pytest.raises(RecommendationPolicyError):
        save_recommendation_policy(memory.path, _synthetic_advice("draft"))
    assert memory.raw == b"{" and memory.writes == 0 and memory.staged == 0


def _accept_advice_method(namespace, source=None):
    import ast
    from pathlib import Path

    if source is None:
        source = (Path(__file__).resolve().parents[1] / "src/mutaui/ui/conflict_recommendations_dialog.py").read_text(
            encoding="utf-8"
        )
    method = next(node for node in ast.walk(ast.parse(source))
                  if isinstance(node, ast.FunctionDef) and node.name == "accept")
    exec(compile(ast.Module(body=[method], type_ignores=[]), "<actual advice editor accept>", "exec"), namespace)
    return namespace["accept"]


def test_advice_actual_editor_accept_keeps_unsaved_candidate_on_review_conflict():
    from types import SimpleNamespace

    old, draft = _synthetic_advice("old"), _synthetic_advice("draft")
    warnings = []

    def fail(_candidate):
        raise RecommendationPolicyError("Recommendation policy changed since review; reopen the advice rules.")

    manager = SimpleNamespace(_has_draft=lambda: False, _candidate_policy=lambda: draft,
                              _save_policy=fail, _accepted_policy=old, _rules=list(draft.rules))
    ns = dict(RecommendationPolicyError=RecommendationPolicyError,
              QMessageBox=SimpleNamespace(warning=lambda *_args: warnings.append(True)), _text=lambda value: value)
    _accept_advice_method(ns)(manager)
    assert warnings == [True]
    assert manager._accepted_policy == old and manager._rules == list(draft.rules)
