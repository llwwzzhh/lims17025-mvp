"""Database invariants for controlled document version identity."""

from app.models.core import DocumentVersion


def test_document_version_identity_is_unique_per_document():
    constraints = {
        constraint.name: tuple(column.name for column in constraint.columns)
        for constraint in DocumentVersion.__table__.constraints
        if constraint.name
    }
    assert constraints["uq_document_versions_document_version"] == ("document_id", "version")
