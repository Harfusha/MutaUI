"""JUnit XML validator for MutaUI CI gates.

Validates that all required test suites ran without failures, errors, or skips,
and enforces structural integrity between suite metadata and testcase elements.
"""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import TypedDict


class JUnitSummary(TypedDict):
    tests: int
    failures: int
    errors: int
    skipped: int


PLATFORM_SKIPS = {
    "windows": {
        "tests/test_global_configuration_read_boundaries.py::test_fifo_global_configuration_reads_return_without_waiting_for_writer",
        "tests/test_ssh_profiles.py::test_config_reader_rejects_fifo_without_waiting_for_a_writer",
        "tests/test_yaml_config.py::test_yaml_fifo_load_returns_without_waiting_for_writer",
        "tests/test_yaml_config.py::test_yaml_file_loader_preserves_regular_file_symlink_support",
        "tests/test_yaml_config_editor.py::test_apply_rejects_source_mode_change_since_preview",
        "tests/test_yaml_config_editor.py::test_apply_rechecks_source_mode_at_replace_boundary",
        "tests/test_conflict_recovery_journal.py::test_invalid_record_text_cannot_create_a_journal[empty]",
        "tests/test_conflict_recovery_journal.py::test_invalid_record_text_cannot_create_a_journal[nul]",
        "tests/test_conflict_recovery_journal.py::test_invalid_record_text_cannot_create_a_journal[null]",
        "tests/test_conflict_recovery_journal.py::test_oversized_record_cannot_create_a_journal",
        "tests/test_conflict_recovery_journal.py::test_relative_journal_root_is_rejected_before_access",
        "tests/test_conflict_recovery_journal.py::test_restore_requires_an_available_record_inside_the_journal[outside]",
        "tests/test_conflict_recovery_journal.py::test_restore_requires_an_available_record_inside_the_journal[missing]",
        "tests/test_conflict_recovery_journal.py::test_restore_refuses_preparation_authority_without_namespace_changes[proposal_device]",
        "tests/test_conflict_recovery_journal.py::test_restore_refuses_preparation_authority_without_namespace_changes[proposal_inode]",
        "tests/test_conflict_recovery_journal.py::test_completed_journal_install_flushes_both_directories_and_preserves_original",
        "tests/test_conflict_recovery_journal.py::test_journal_install_refuses_stale_authority_before_creating_records[directory_path]",
        "tests/test_conflict_recovery_journal.py::test_journal_install_refuses_stale_authority_before_creating_records[record_directory]",
        "tests/test_conflict_recovery_journal.py::test_journal_install_refuses_stale_authority_before_creating_records[original_inode]",
        "tests/test_conflict_recovery_journal.py::test_journal_install_rechecks_original_after_record_publication",
        "tests/test_conflict_recovery_journal.py::test_original_flush_failure_retains_both_files_and_the_record",
        "tests/test_log_stream.py::test_tail_rejects_fifo_without_blocking_or_changing_progress",
        "tests/test_log_stream.py::test_tail_still_accepts_symlink_to_regular_log",
        "tests/test_instance_lifecycle.py::test_instance_lock_refuses_preexisting_untrusted_runtime_path[symlink]",
        "tests/test_conflict_recovery_journal.py::test_journaled_install_refuses_proposal_changed_after_capture",
        "tests/test_conflict_recovery_journal.py::test_recovery_record_survives_abrupt_process_exit",
        "tests/test_conflict_recovery_journal.py::test_recovery_journal_refuses_malformed_entry",
        "tests/test_conflict_recovery_journal.py::test_recovery_journal_refuses_untrusted_directory",
        "tests/test_conflict_recovery_journal.py::test_recovery_journal_refuses_symlinked_entry",
        "tests/test_conflict_recovery_journal.py::test_recovery_journal_refuses_moved_directory",
        "tests/test_conflict_recovery_journal.py::test_recovery_journal_rejects_incomplete_operation",
        "tests/test_conflict_recovery_journal.py::test_recovery_journal_rejects_unsafe_operation_paths",
        "tests/test_conflict_recovery_journal.py::test_recovery_journal_preserves_native_digest_as_opaque_text",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_preserves_valid_entries_beside_corruption",
        "tests/test_conflict_recovery_journal.py::test_interrupted_record_publication_preserves_previous_records[created]",
        "tests/test_conflict_recovery_journal.py::test_interrupted_record_publication_preserves_previous_records[flushed]",
        "tests/test_conflict_recovery_journal.py::test_record_publication_never_replaces_existing_record",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_rejects_hardlinked_entries[json]",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_rejects_hardlinked_entries[pending]",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_refuses_entry_changed_during_read",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_reports_unsafe_entries_without_hiding_valid_records[invalid_schema]",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_reports_unsafe_entries_without_hiding_valid_records[recursive_json]",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_reports_unsafe_entries_without_hiding_valid_records[oversized_pending]",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_reports_unsafe_entries_without_hiding_valid_records[public_pending]",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_rejects_directory_permissions_changed_during_read",
        "tests/test_conflict_recovery_journal.py::test_failed_record_flush_never_publishes_recovery_authority",
        "tests/test_conflict_recovery_journal.py::test_recovery_refuses_replaced_target_directory",
        "tests/test_conflict_recovery_journal.py::test_recovery_reports_concurrent_change_before_link",
        "tests/test_conflict_recovery_journal.py::test_recovery_reports_directory_moved_during_link",
        "tests/test_conflict_recovery_journal.py::test_journaled_install_stops_if_directory_sync_fails_after_move[first]",
        "tests/test_conflict_recovery_journal.py::test_journaled_install_stops_if_directory_sync_fails_after_move[second]",
        "tests/test_conflict_recovery_journal.py::test_journaled_install_records_before_first_namespace_change",
        "tests/test_conflict_recovery_journal.py::test_journaled_install_survives_exit_after_original_move[1]",
        "tests/test_conflict_recovery_journal.py::test_journaled_install_survives_exit_after_original_move[2]",
        "tests/test_conflict_recovery_journal.py::test_recovery_refuses_fifo_without_waiting",
        "tests/test_conflict_resolver.py::test_linux_recovery_never_overwrites_new_target[False]",
        "tests/test_conflict_resolver.py::test_linux_recovery_never_overwrites_new_target[True]",
        "tests/test_conflict_resolver.py::test_linux_recovery_uses_open_original_if_quarantine_swapped",
        "tests/test_conflict_resolver.py::test_linux_recovery_refuses_concurrent_target_creation",
        "tests/test_concurrency_and_conflict_safety.py::test_audit_refuses_symlink_swapped_before_open[read]",
        "tests/test_concurrency_and_conflict_safety.py::test_audit_refuses_symlink_swapped_before_open[append]",
        "tests/test_conflict_resolver.py::test_atomic_replace_preserves_exact_mode_under_restrictive_umask",
        "tests/test_conflict_resolver.py::test_posix_rename_no_replace_preserves_occupied_destination",
        "tests/test_conflict_resolver.py::test_posix_quarantine_preserves_concurrent_process_writes",
        "tests/test_conflict_resolver.py::test_posix_quarantine_must_recheck_source_identity",
        "tests/test_conflict_resolver.py::test_posix_quarantine_install_preserves_races[none]",
        "tests/test_conflict_resolver.py::test_posix_quarantine_install_preserves_races[competing]",
        "tests/test_conflict_resolver.py::test_posix_quarantine_install_preserves_races[source_swapped]",
        "tests/test_conflict_resolver.py::test_posix_quarantine_install_preserves_races[replacement_swapped]",
        "tests/test_conflict_resolver.py::test_posix_quarantine_detects_writer_after_original_moves[False]",
        "tests/test_conflict_resolver.py::test_posix_quarantine_detects_writer_after_original_moves[True]",
        "tests/test_conflict_resolver.py::test_posix_quarantine_rejects_bad_replacement_name_before_moving_original",
        "tests/test_conflict_resolver.py::test_posix_quarantine_rejects_closed_proposal_before_moving_original",
        "tests/test_conflict_resolver.py::test_posix_quarantine_rejects_hardlinked_original_before_moving",
        "tests/test_conflict_resolver.py::test_posix_quarantine_refuses_permission_change_before_moving_original",
        "tests/test_conflict_resolver.py::test_posix_quarantine_refuses_lost_extended_attributes_before_moving",
        "tests/test_conflict_resolver.py::test_posix_quarantine_preserves_matching_extended_attributes",
        "tests/test_conflict_resolver.py::test_posix_quarantine_detects_attribute_change_during_preflight",
        "tests/test_conflict_resolver.py::test_posix_quarantine_refuses_symlink_before_moving_original[original]",
        "tests/test_conflict_resolver.py::test_posix_quarantine_refuses_symlink_before_moving_original[proposal]",
        "tests/test_conflict_resolver.py::test_posix_conflict_inspection_refuses_symlink_swapped_at_open",
        "tests/test_conflict_resolver.py::test_posix_conflict_inspection_refuses_parent_swapped_at_open",
        "tests/test_conflict_resolver.py::test_posix_conflict_inspection_refuses_parent_moved_during_read",
        "tests/test_conflict_resolver.py::test_posix_replace_refuses_symlinked_ancestor_after_preview",
        "tests/test_conflict_resolver.py::test_posix_replace_refuses_ancestor_moved_during_write",
        "tests/test_mutagen_integration.py::test_real_native_conflict_resolution_flushes_and_verifies_exact_session",
    },
    "linux": {
        "tests/test_project_watch_child.py::test_pythonw_stdio_duplicates_full_width_handle_without_closing_original[True]",
        "tests/test_project_watch_child.py::test_pythonw_stdio_duplicates_full_width_handle_without_closing_original[False]",
        "tests/test_project_watch_child.py::test_pythonw_stdio_rejects_pointer_width_invalid_handle",
        "tests/test_launch_output.py::test_pythonw_default_stream_routes_preserve_text_output_contract[version]",
        "tests/test_launch_output.py::test_pythonw_default_stream_routes_preserve_text_output_contract[help]",
        "tests/test_launch_output.py::test_pythonw_default_stream_routes_preserve_text_output_contract[invalid]",
        "tests/test_launch_output.py::test_pythonw_launch_output_uses_real_inherited_handles[pipe-version]",
        "tests/test_launch_output.py::test_pythonw_launch_output_uses_real_inherited_handles[pipe-help]",
        "tests/test_launch_output.py::test_pythonw_launch_output_uses_real_inherited_handles[pipe-invalid]",
        "tests/test_launch_output.py::test_pythonw_launch_output_uses_real_inherited_handles[missing_handle-version]",
        "tests/test_launch_output.py::test_pythonw_launch_output_uses_real_inherited_handles[missing_handle-help]",
        "tests/test_launch_output.py::test_pythonw_launch_output_uses_real_inherited_handles[missing_handle-invalid]",
        "tests/test_conflict_proposal_security_windows.py::test_private_proposal_preserves_exact_target_security_after_native_install[inherited]",
        "tests/test_conflict_proposal_security_windows.py::test_private_proposal_preserves_exact_target_security_after_native_install[protected]",
        "tests/test_conflict_proposal_security_windows.py::test_descriptor_setter_refuses_handles_without_required_access[write_dac]",
        "tests/test_conflict_proposal_security_windows.py::test_descriptor_setter_refuses_handles_without_required_access[write_owner]",
        "tests/test_conflict_proposal_security_windows.py::test_changed_proposal_descriptor_is_rejected_without_repair_or_namespace_change",
        "tests/test_conflict_proposal_security_windows.py::test_security_is_private_until_install_and_restored_only_for_staged_proposal[before_move]",
        "tests/test_conflict_proposal_security_windows.py::test_security_is_private_until_install_and_restored_only_for_staged_proposal[after_original]",
        "tests/test_conflict_proposal_security_windows.py::test_security_is_private_until_install_and_restored_only_for_staged_proposal[after_install]",
        "tests/test_conflict_proposal_security_windows.py::test_native_security_change_is_reverted_when_its_readback_stage_fails",
        "tests/test_conflict_proposal_security_windows.py::test_unprepared_mismatched_proposal_remains_rejected_by_native_equality",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backup_directory_has_private_owner_and_refuses_collision",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_resume_during_install]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_resume_after_quarantine]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_observer_after_quarantine]",
        "tests/test_conflict_recovery_windows.py::test_journal_rejects_hardlinked_pending_entry",
        "tests/test_conflict_recovery_windows.py::test_record_publication_never_replaces_existing_record",
        "tests/test_conflict_recovery_windows.py::test_interrupted_record_publication_preserves_previous_records[created]",
        "tests/test_conflict_recovery_windows.py::test_interrupted_record_publication_preserves_previous_records[flushed]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_observer_before_install]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_resume_before_install]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_observer]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_resume]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[observer_before_proposal]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[observer_before_install]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[resumed_before_proposal]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[resumed_before_install]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_process_exit_after_proposal_creation_retains_manifest",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[proposal_interrupted]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_rejects_disabled_manual_writes",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[success]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[winner_changed]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[loser_changed]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[0]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[1]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[2]",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_accepts_private_owner_directory",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_rejects_directory_granted_to_everyone",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_survives_abrupt_process_exit",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_refuses_incomplete_record",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_rejects_case_alias_and_alternate_stream",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_refuses_hardlinked_record",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_rejects_record_granted_to_everyone",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_detects_acl_change_while_pinned",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_survives_exit_after_original_move[1]",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_survives_exit_after_original_move[2]",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_preserves_competing_target",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_rejects_replaced_proposal[content]",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_rejects_replaced_proposal[identity]",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_refuses_removed_record_before_move",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_is_pinned_through_file_moves",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_blocks_concurrent_proposal_write",
        "tests/test_conflict_recovery_windows.py::test_windows_winner_handle_blocks_concurrent_write_and_replace",
        "tests/test_conflict_recovery_windows.py::test_windows_winner_handle_refuses_stale_preview",
        "tests/test_conflict_recovery_windows.py::test_windows_winner_handle_refuses_existing_writable_mapping",
        "tests/test_conflict_recovery_windows.py::test_windows_winner_handle_refuses_hardlinked_source",
        "tests/test_conflict_recovery_windows.py::test_windows_conflict_install_refuses_unmatched_winner[winner]",
        "tests/test_conflict_recovery_windows.py::test_windows_conflict_install_refuses_unmatched_winner[proposal]",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_is_pinned_through_recovery",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_runs_with_exact_session_paused",
        "tests/test_conflict_recovery_windows.py::test_windows_conflict_inspector_shows_real_recovery_record",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_retains_files_on_flush_failure[first]",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_retains_files_on_flush_failure[second]",
        "tests/test_conflict_resolver.py::test_windows_quarantine_refuses_different_security_before_move",
        "tests/test_conflict_resolver.py::test_windows_quarantine_refuses_unreadable_security_before_move",
        "tests/test_conflict_resolver.py::test_windows_quarantine_refuses_alternate_stream_before_move[original]",
        "tests/test_conflict_resolver.py::test_windows_quarantine_refuses_alternate_stream_before_move[replacement]",
        "tests/test_conflict_resolver.py::test_windows_recovery_never_overwrites_new_target[False]",
        "tests/test_conflict_resolver.py::test_windows_recovery_never_overwrites_new_target[True]",
        "tests/test_conflict_resolver.py::test_windows_recovery_refuses_concurrent_target_creation",
        "tests/test_conflict_resolver.py::test_windows_recovery_rejects_unsafe_target_names[../escape]",
        "tests/test_conflict_resolver.py::test_windows_recovery_rejects_unsafe_target_names[file:stream]",
        r"tests/test_conflict_resolver.py::test_windows_recovery_rejects_unsafe_target_names[nul\x00name]",
        "tests/test_mutagen_integration.py::test_real_native_conflict_resolution_flushes_and_verifies_exact_session",
        "tests/test_conflict_resolver.py::test_windows_quarantine_install_preserves_competing_creation[False]",
        "tests/test_conflict_resolver.py::test_windows_quarantine_install_preserves_competing_creation[True]",
        "tests/test_conflict_resolver.py::test_windows_quarantine_rejects_invalid_handle_before_moving_original",
        "tests/test_conflict_resolver.py::test_windows_handle_rename_defaults_to_no_replace",
        "tests/test_conflict_resolver.py::test_windows_conflict_inspection_refuses_file_swapped_at_open",
        "tests/test_conflict_resolver.py::test_windows_exclusive_target_denies_competing_process_posix_replace",
        "tests/test_conflict_resolver.py::test_windows_prototype_overwrites_competing_posix_rename",
        "tests/test_conflict_resolver.py::test_windows_posix_replace_keeps_existing_target_handles_valid",
        "tests/test_conflict_resolver.py::test_windows_atomic_replace_pins_ancestors_during_rename",
        "tests/test_conflict_resolver.py::test_windows_atomic_replace_rechecks_target_after_temp_is_ready",
        "tests/test_conflict_resolver.py::test_windows_atomic_replace_blocks_writers_until_rename",
        "tests/test_conflict_resolver.py::test_windows_atomic_replace_blocks_rename_based_writer_until_rename",
        "tests/test_conflict_resolver.py::test_windows_atomic_replace_refuses_target_with_existing_writer",
        "tests/test_conflict_recovery_windows.py::test_windows_recovery_rejects_missing_authority_before_native_calls",
        "tests/test_conflict_resolver.py::test_windows_atomic_replace_requires_directory_identity_chain",
        "tests/test_conflict_resolver.py::test_windows_directory_chain_rejects_relative_path",
    },
    "darwin": {
        "tests/test_project_watch_child.py::test_pythonw_stdio_duplicates_full_width_handle_without_closing_original[True]",
        "tests/test_project_watch_child.py::test_pythonw_stdio_duplicates_full_width_handle_without_closing_original[False]",
        "tests/test_project_watch_child.py::test_pythonw_stdio_rejects_pointer_width_invalid_handle",
        "tests/test_launch_output.py::test_pythonw_default_stream_routes_preserve_text_output_contract[version]",
        "tests/test_launch_output.py::test_pythonw_default_stream_routes_preserve_text_output_contract[help]",
        "tests/test_launch_output.py::test_pythonw_default_stream_routes_preserve_text_output_contract[invalid]",
        "tests/test_launch_output.py::test_pythonw_launch_output_uses_real_inherited_handles[pipe-version]",
        "tests/test_launch_output.py::test_pythonw_launch_output_uses_real_inherited_handles[pipe-help]",
        "tests/test_launch_output.py::test_pythonw_launch_output_uses_real_inherited_handles[pipe-invalid]",
        "tests/test_launch_output.py::test_pythonw_launch_output_uses_real_inherited_handles[missing_handle-version]",
        "tests/test_launch_output.py::test_pythonw_launch_output_uses_real_inherited_handles[missing_handle-help]",
        "tests/test_launch_output.py::test_pythonw_launch_output_uses_real_inherited_handles[missing_handle-invalid]",
        "tests/test_conflict_proposal_security_windows.py::test_private_proposal_preserves_exact_target_security_after_native_install[inherited]",
        "tests/test_conflict_proposal_security_windows.py::test_private_proposal_preserves_exact_target_security_after_native_install[protected]",
        "tests/test_conflict_proposal_security_windows.py::test_descriptor_setter_refuses_handles_without_required_access[write_dac]",
        "tests/test_conflict_proposal_security_windows.py::test_descriptor_setter_refuses_handles_without_required_access[write_owner]",
        "tests/test_conflict_proposal_security_windows.py::test_changed_proposal_descriptor_is_rejected_without_repair_or_namespace_change",
        "tests/test_conflict_proposal_security_windows.py::test_security_is_private_until_install_and_restored_only_for_staged_proposal[before_move]",
        "tests/test_conflict_proposal_security_windows.py::test_security_is_private_until_install_and_restored_only_for_staged_proposal[after_original]",
        "tests/test_conflict_proposal_security_windows.py::test_security_is_private_until_install_and_restored_only_for_staged_proposal[after_install]",
        "tests/test_conflict_proposal_security_windows.py::test_native_security_change_is_reverted_when_its_readback_stage_fails",
        "tests/test_conflict_proposal_security_windows.py::test_unprepared_mismatched_proposal_remains_rejected_by_native_equality",
        "tests/test_conflict_recovery_journal.py::test_invalid_record_text_cannot_create_a_journal[empty]",
        "tests/test_conflict_recovery_journal.py::test_invalid_record_text_cannot_create_a_journal[nul]",
        "tests/test_conflict_recovery_journal.py::test_invalid_record_text_cannot_create_a_journal[null]",
        "tests/test_conflict_recovery_journal.py::test_oversized_record_cannot_create_a_journal",
        "tests/test_conflict_recovery_journal.py::test_relative_journal_root_is_rejected_before_access",
        "tests/test_conflict_recovery_journal.py::test_restore_requires_an_available_record_inside_the_journal[outside]",
        "tests/test_conflict_recovery_journal.py::test_restore_requires_an_available_record_inside_the_journal[missing]",
        "tests/test_conflict_recovery_journal.py::test_restore_refuses_preparation_authority_without_namespace_changes[proposal_device]",
        "tests/test_conflict_recovery_journal.py::test_restore_refuses_preparation_authority_without_namespace_changes[proposal_inode]",
        "tests/test_conflict_recovery_journal.py::test_completed_journal_install_flushes_both_directories_and_preserves_original",
        "tests/test_conflict_recovery_journal.py::test_journal_install_refuses_stale_authority_before_creating_records[directory_path]",
        "tests/test_conflict_recovery_journal.py::test_journal_install_refuses_stale_authority_before_creating_records[record_directory]",
        "tests/test_conflict_recovery_journal.py::test_journal_install_refuses_stale_authority_before_creating_records[original_inode]",
        "tests/test_conflict_recovery_journal.py::test_journal_install_rechecks_original_after_record_publication",
        "tests/test_conflict_recovery_journal.py::test_original_flush_failure_retains_both_files_and_the_record",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backup_directory_has_private_owner_and_refuses_collision",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_resume_during_install]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_resume_after_quarantine]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_observer_after_quarantine]",
        "tests/test_conflict_recovery_windows.py::test_journal_rejects_hardlinked_pending_entry",
        "tests/test_conflict_recovery_windows.py::test_record_publication_never_replaces_existing_record",
        "tests/test_conflict_recovery_windows.py::test_interrupted_record_publication_preserves_previous_records[created]",
        "tests/test_conflict_recovery_windows.py::test_interrupted_record_publication_preserves_previous_records[flushed]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_observer_before_install]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_resume_before_install]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_observer]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_resume]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[observer_before_proposal]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[observer_before_install]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[resumed_before_proposal]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[resumed_before_install]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_process_exit_after_proposal_creation_retains_manifest",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[proposal_interrupted]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_rejects_disabled_manual_writes",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[success]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[winner_changed]",
        "tests/test_manual_resolution_windows_candidate.py::test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[loser_changed]",
        "tests/test_conflict_recovery_journal.py::test_journaled_install_refuses_proposal_changed_after_capture",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[0]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[1]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[2]",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_accepts_private_owner_directory",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_rejects_directory_granted_to_everyone",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_survives_abrupt_process_exit",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_refuses_incomplete_record",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_rejects_case_alias_and_alternate_stream",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_refuses_hardlinked_record",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_rejects_record_granted_to_everyone",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_detects_acl_change_while_pinned",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_survives_exit_after_original_move[1]",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_survives_exit_after_original_move[2]",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_preserves_competing_target",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_rejects_replaced_proposal[content]",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_rejects_replaced_proposal[identity]",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_refuses_removed_record_before_move",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_is_pinned_through_file_moves",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_blocks_concurrent_proposal_write",
        "tests/test_conflict_recovery_windows.py::test_windows_winner_handle_blocks_concurrent_write_and_replace",
        "tests/test_conflict_recovery_windows.py::test_windows_winner_handle_refuses_stale_preview",
        "tests/test_conflict_recovery_windows.py::test_windows_winner_handle_refuses_existing_writable_mapping",
        "tests/test_conflict_recovery_windows.py::test_windows_winner_handle_refuses_hardlinked_source",
        "tests/test_conflict_recovery_windows.py::test_windows_conflict_install_refuses_unmatched_winner[winner]",
        "tests/test_conflict_recovery_windows.py::test_windows_conflict_install_refuses_unmatched_winner[proposal]",
        "tests/test_conflict_recovery_windows.py::test_windows_journal_is_pinned_through_recovery",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_runs_with_exact_session_paused",
        "tests/test_conflict_recovery_windows.py::test_windows_conflict_inspector_shows_real_recovery_record",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_retains_files_on_flush_failure[first]",
        "tests/test_conflict_recovery_windows.py::test_windows_journaled_install_retains_files_on_flush_failure[second]",
        "tests/test_conflict_recovery_journal.py::test_recovery_record_survives_abrupt_process_exit",
        "tests/test_conflict_recovery_journal.py::test_recovery_journal_refuses_malformed_entry",
        "tests/test_conflict_recovery_journal.py::test_recovery_journal_refuses_untrusted_directory",
        "tests/test_conflict_recovery_journal.py::test_recovery_journal_refuses_symlinked_entry",
        "tests/test_conflict_recovery_journal.py::test_recovery_journal_refuses_moved_directory",
        "tests/test_conflict_recovery_journal.py::test_recovery_journal_rejects_incomplete_operation",
        "tests/test_conflict_recovery_journal.py::test_recovery_journal_rejects_unsafe_operation_paths",
        "tests/test_conflict_recovery_journal.py::test_recovery_journal_preserves_native_digest_as_opaque_text",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_preserves_valid_entries_beside_corruption",
        "tests/test_conflict_recovery_journal.py::test_interrupted_record_publication_preserves_previous_records[created]",
        "tests/test_conflict_recovery_journal.py::test_interrupted_record_publication_preserves_previous_records[flushed]",
        "tests/test_conflict_recovery_journal.py::test_record_publication_never_replaces_existing_record",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_rejects_hardlinked_entries[json]",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_rejects_hardlinked_entries[pending]",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_refuses_entry_changed_during_read",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_reports_unsafe_entries_without_hiding_valid_records[invalid_schema]",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_reports_unsafe_entries_without_hiding_valid_records[recursive_json]",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_reports_unsafe_entries_without_hiding_valid_records[oversized_pending]",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_reports_unsafe_entries_without_hiding_valid_records[public_pending]",
        "tests/test_conflict_recovery_journal.py::test_recovery_inspection_rejects_directory_permissions_changed_during_read",
        "tests/test_conflict_recovery_journal.py::test_failed_record_flush_never_publishes_recovery_authority",
        "tests/test_conflict_recovery_journal.py::test_recovery_refuses_replaced_target_directory",
        "tests/test_conflict_recovery_journal.py::test_recovery_reports_concurrent_change_before_link",
        "tests/test_conflict_recovery_journal.py::test_recovery_reports_directory_moved_during_link",
        "tests/test_conflict_recovery_journal.py::test_journaled_install_stops_if_directory_sync_fails_after_move[first]",
        "tests/test_conflict_recovery_journal.py::test_journaled_install_stops_if_directory_sync_fails_after_move[second]",
        "tests/test_conflict_recovery_journal.py::test_journaled_install_records_before_first_namespace_change",
        "tests/test_conflict_recovery_journal.py::test_journaled_install_survives_exit_after_original_move[1]",
        "tests/test_conflict_recovery_journal.py::test_journaled_install_survives_exit_after_original_move[2]",
        "tests/test_conflict_recovery_journal.py::test_recovery_refuses_fifo_without_waiting",
        "tests/test_conflict_resolver.py::test_windows_quarantine_refuses_different_security_before_move",
        "tests/test_conflict_resolver.py::test_windows_quarantine_refuses_unreadable_security_before_move",
        "tests/test_conflict_resolver.py::test_windows_quarantine_refuses_alternate_stream_before_move[original]",
        "tests/test_conflict_resolver.py::test_windows_quarantine_refuses_alternate_stream_before_move[replacement]",
        "tests/test_conflict_resolver.py::test_windows_recovery_never_overwrites_new_target[False]",
        "tests/test_conflict_resolver.py::test_windows_recovery_never_overwrites_new_target[True]",
        "tests/test_conflict_resolver.py::test_windows_recovery_refuses_concurrent_target_creation",
        "tests/test_conflict_resolver.py::test_windows_recovery_rejects_unsafe_target_names[../escape]",
        "tests/test_conflict_resolver.py::test_windows_recovery_rejects_unsafe_target_names[file:stream]",
        r"tests/test_conflict_resolver.py::test_windows_recovery_rejects_unsafe_target_names[nul\x00name]",
        "tests/test_conflict_resolver.py::test_linux_recovery_never_overwrites_new_target[False]",
        "tests/test_conflict_resolver.py::test_linux_recovery_never_overwrites_new_target[True]",
        "tests/test_conflict_resolver.py::test_linux_recovery_uses_open_original_if_quarantine_swapped",
        "tests/test_conflict_resolver.py::test_linux_recovery_refuses_concurrent_target_creation",
        "tests/test_mutagen_integration.py::test_real_native_conflict_resolution_flushes_and_verifies_exact_session",
        "tests/test_conflict_resolver.py::test_posix_quarantine_refuses_lost_extended_attributes_before_moving",
        "tests/test_conflict_resolver.py::test_posix_quarantine_preserves_matching_extended_attributes",
        "tests/test_conflict_resolver.py::test_posix_quarantine_detects_attribute_change_during_preflight",
        "tests/test_conflict_resolver.py::test_windows_quarantine_install_preserves_competing_creation[False]",
        "tests/test_conflict_resolver.py::test_windows_quarantine_install_preserves_competing_creation[True]",
        "tests/test_conflict_resolver.py::test_windows_quarantine_rejects_invalid_handle_before_moving_original",
        "tests/test_conflict_resolver.py::test_windows_handle_rename_defaults_to_no_replace",
        "tests/test_conflict_resolver.py::test_windows_conflict_inspection_refuses_file_swapped_at_open",
        "tests/test_conflict_resolver.py::test_windows_exclusive_target_denies_competing_process_posix_replace",
        "tests/test_conflict_resolver.py::test_windows_prototype_overwrites_competing_posix_rename",
        "tests/test_conflict_resolver.py::test_windows_posix_replace_keeps_existing_target_handles_valid",
        "tests/test_conflict_resolver.py::test_windows_atomic_replace_pins_ancestors_during_rename",
        "tests/test_conflict_resolver.py::test_windows_atomic_replace_rechecks_target_after_temp_is_ready",
        "tests/test_conflict_resolver.py::test_windows_atomic_replace_blocks_writers_until_rename",
        "tests/test_conflict_resolver.py::test_windows_atomic_replace_blocks_rename_based_writer_until_rename",
        "tests/test_conflict_resolver.py::test_windows_atomic_replace_refuses_target_with_existing_writer",
        "tests/test_conflict_recovery_windows.py::test_windows_recovery_rejects_missing_authority_before_native_calls",
        "tests/test_conflict_resolver.py::test_windows_atomic_replace_requires_directory_identity_chain",
        "tests/test_conflict_resolver.py::test_windows_directory_chain_rejects_relative_path",
    },
}

WINDOWS_CAPABILITY_SKIPS = {
    "tests/test_log_stream.py::test_tail_still_accepts_symlink_to_regular_log",
    "tests/test_instance_lifecycle.py::test_instance_lock_refuses_preexisting_untrusted_runtime_path[symlink]",
}


def platform_skips(platform: str) -> set[str]:
    key = {"win32": "windows", "nt": "windows", "macos": "darwin", "mac": "darwin"}.get(
        platform, platform
    )
    if key not in PLATFORM_SKIPS:
        raise ValueError(f"Unsupported platform skip policy: {platform}")
    return set(PLATFORM_SKIPS[key])


def parse_and_validate_junit(
    xml_path: str | Path,
    allow_skipped: bool = False,
    expected_skipped: set[str] | None = None,
) -> JUnitSummary:
    path = Path(xml_path)
    if not path.is_file():
        raise FileNotFoundError(f"JUnit XML report not found at {path}")

    try:
        tree = ET.parse(path)
    except Exception as exc:
        raise ValueError(f"Failed to parse JUnit XML report at {path}: {exc}") from exc

    root = tree.getroot()
    if root is None or (root.tag != "testsuites" and root.tag != "testsuite"):
        raise ValueError(
            f"Invalid JUnit XML structure at {path}: root tag must be <testsuites> or <testsuite>, got <{getattr(root, 'tag', None)}>"
        )

    # Derive actual counts solely from leaf testcase elements. Nested testsuite
    # summary attributes are aggregate metadata and must not be double-counted.
    cases = list(root.iter("testcase"))
    total_tests = len(cases)
    failures = sum(case.find("failure") is not None for case in cases)
    errors = sum(case.find("error") is not None for case in cases)
    skipped = sum(case.find("skipped") is not None for case in cases)
    if expected_skipped is not None:
        observed_skips = set()
        observed_cases = set()
        for case in cases:
            module = case.get("classname", "").replace(".", "/")
            module = module.removesuffix("/py") + ".py"
            test_id = f"{module}::{case.get('name', '')}"
            observed_cases.add(test_id)
            skipped_case = case.find("skipped")
            if skipped_case is not None:
                observed_skips.add(test_id)
        capability_skips = (
            WINDOWS_CAPABILITY_SKIPS if expected_skipped >= WINDOWS_CAPABILITY_SKIPS else set()
        )
        unexpected = observed_skips - expected_skipped
        missing = expected_skipped - observed_skips - capability_skips
        missing_capability_tests = capability_skips - observed_cases
        if missing_capability_tests:
            missing.update(missing_capability_tests)
        if unexpected or missing:
            raise ValueError(
                "JUnit platform skips differ from policy: "
                f"unexpected={sorted(unexpected)}, "
                f"missing={sorted(missing)}"
            )

    # Verify all available suite metadata *against all descendant cases*. This
    # also rejects forged "10 passed" XML containing only one real test case.
    for suite in root.iter("testsuite"):
        descendants = list(suite.iter("testcase"))
        actual = {
            "tests": len(descendants),
            "failures": sum(case.find("failure") is not None for case in descendants),
            "errors": sum(case.find("error") is not None for case in descendants),
            "skipped": sum(case.find("skipped") is not None for case in descendants),
        }
        for field, observed in actual.items():
            declared = suite.get(field)
            if declared is None:
                continue
            try:
                reported = int(declared)
            except ValueError as exc:
                raise ValueError(f"Invalid JUnit {field} counter") from exc
            if reported != observed:
                raise ValueError(
                    f"JUnit XML inconsistent summary in suite '{suite.get('name', 'default')}': "
                    f"declared {field}={reported} but found {observed} actual test entries."
                )

    # Some generators also place aggregate counters on the testsuites root.
    if root.tag == "testsuites":
        actual = {
            "tests": total_tests,
            "failures": failures,
            "errors": errors,
            "skipped": skipped,
        }
        for field, observed in actual.items():
            declared = root.get(field)
            if declared is not None and int(declared) != observed:
                raise ValueError("JUnit XML inconsistent summary at root testsuites")

    summary: JUnitSummary = {
        "tests": total_tests,
        "failures": failures,
        "errors": errors,
        "skipped": skipped,
    }

    if total_tests == 0:
        raise ValueError(f"JUnit XML report at {path} contains 0 executed tests.")
    if failures > 0:
        raise ValueError(f"JUnit validation failed: {failures} test failure(s) recorded in {path}.")
    if errors > 0:
        raise ValueError(f"JUnit validation failed: {errors} test error(s) recorded in {path}.")
    if skipped > 0 and not allow_skipped and expected_skipped is None:
        raise ValueError(
            f"JUnit validation failed: {skipped} skipped test(s) recorded in {path}. "
            "CI quality gates require 0 skipped tests."
        )

    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate JUnit XML reports for CI gatekeeping.")
    parser.add_argument("xml_path", type=Path, help="Path to JUnit XML file")
    parser.add_argument(
        "--allow-skipped",
        action="store_true",
        help="Allow skipped tests (default: disallow)",
    )
    parser.add_argument("--platform", choices=("windows", "linux", "darwin"))
    args = parser.parse_args(argv)

    try:
        summary = parse_and_validate_junit(
            args.xml_path,
            allow_skipped=args.allow_skipped,
            expected_skipped=platform_skips(args.platform) if args.platform else None,
        )
        print(
            f"JUnit validation passed: {summary['tests']} tests executed, "
            f"0 failures, 0 errors, {summary['skipped']} skipped."
        )
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
