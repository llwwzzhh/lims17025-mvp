"""Safety tests for synthetic trial acceptance database isolation."""
import pytest

from app.trial_acceptance_safety import validate_disposable_database_url


@pytest.mark.parametrize(
    "database_url",
    [
        "postgresql+asyncpg://lims:secret@localhost:5432/lims_trial_acceptance",
        "postgresql+asyncpg://lims:secret@127.0.0.1:5432/lims_e2e",
        "postgresql+asyncpg://lims:secret@[::1]:5432/lims_test",
    ],
)
def test_acceptance_guard_allows_only_local_explicitly_disposable_databases(database_url):
    url = validate_disposable_database_url(database_url)
    assert url.database is not None
    assert any(token in url.database.lower() for token in ("trial", "e2e", "test"))


@pytest.mark.parametrize(
    "database_url, message",
    [
        ("postgresql+asyncpg://lims:secret@db.internal:5432/lims_trial", "local/loopback"),
        ("postgresql+asyncpg://lims:secret@localhost:5432/lims", "trial, e2e or test"),
        ("postgresql+asyncpg://lims:secret@localhost:5432/production", "trial, e2e or test"),
        ("not-a-database-url", "invalid"),
    ],
)
def test_acceptance_guard_rejects_remote_or_ambiguous_database_targets(database_url, message):
    with pytest.raises(ValueError, match=message):
        validate_disposable_database_url(database_url)
