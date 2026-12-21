"""Shared guardrails for synthetic trial acceptance database targets."""
from sqlalchemy.engine import URL, make_url


def validate_disposable_database_url(database_url: str) -> URL:
    """Return a parsed URL only when it points at an explicitly disposable local database."""
    try:
        url = make_url(database_url)
    except Exception as exc:
        raise ValueError("Refusing synthetic acceptance: DATABASE_URL is invalid.") from exc
    if url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Refusing synthetic acceptance: PostgreSQL must be local/loopback.")
    if not url.database or not any(token in url.database.lower() for token in ("trial", "e2e", "test")):
        raise ValueError("Refusing synthetic acceptance: database name must contain trial, e2e or test.")
    return url
