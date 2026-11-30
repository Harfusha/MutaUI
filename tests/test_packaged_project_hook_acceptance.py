from mutaui.services.packaged_project_acceptance import run_project_hook_acceptance


def test_project_hook_acceptance_self_test_uses_no_real_cli():
    run_project_hook_acceptance()
