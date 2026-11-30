"""The release gate must catch event failures even when the flow returns zero."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('check_prefect', Path(__file__).parents[1] / 'scripts/check_prefect.py')
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def good_report():
    return dict(status='passed', completed_tasks=4, completed_flows=2,
                marker_received=True, extractor_attempts=1)


def test_isolated_config_unsets_empty_url_instead_of_setting_a_blank_url(tmp_path):
    original = {'PREFECT_API_URL': '', 'PREFECT_API_KEY': 'private',
                'PREFECT_PROFILES_PATH': 'private-profile', 'PATH': 'keep', 'PYTHONPATH': 'remove'}
    env = checker.local_environment(original, tmp_path)
    assert 'PREFECT_API_URL' not in env and 'PREFECT_API_KEY' not in env
    assert env['PATH'] == 'keep' and 'PYTHONPATH' not in env
    assert env['PREFECT_SERVER_ANALYTICS_ENABLED'] == 'false'
    assert env['PREFECT_PROFILES_PATH'] == str((tmp_path / 'profiles.toml').resolve())
    assert original['PREFECT_API_URL'] == ''


@pytest.mark.parametrize('message', [
    "ERROR | Service 'EventsWorker' failed with 3 pending items.",
    'EventsWorker failed', 'Traceback (most recent call last):', 'CRITICAL | failed',
])
def test_successful_process_with_event_errors_fails_release(message):
    with pytest.raises(RuntimeError, match='logged an error'):
        checker.validate_run(0, message, good_report())


@pytest.mark.parametrize('update', [{'marker_received': False}, {'completed_tasks': 0},
                                   {'completed_flows': 1}, {'extractor_attempts': 2}])
def test_missing_receipts_or_replayed_extraction_fail_release(update):
    with pytest.raises(RuntimeError):
        checker.validate_run(0, 'Completed', {**good_report(), **update})


def test_verified_receipts_pass_but_missing_report_and_nonzero_exit_do_not():
    checker.validate_run(0, 'Completed', good_report())
    with pytest.raises(RuntimeError):
        checker.validate_run(1, '', good_report())
    with pytest.raises(RuntimeError):
        checker.validate_run(0, '', None)
