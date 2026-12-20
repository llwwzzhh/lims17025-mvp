"""Guard the Alembic revision graph against disconnected or ambiguous history."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def _script_directory() -> ScriptDirectory:
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    return ScriptDirectory.from_config(config)


def test_migration_history_has_exactly_one_head():
    assert len(_script_directory().get_heads()) == 1


def test_every_migration_parent_resolves_inside_the_revision_graph():
    scripts = _script_directory()
    revisions = {revision.revision: revision for revision in scripts.walk_revisions()}
    assert revisions
    for revision in revisions.values():
        parents = revision.down_revision
        if parents is None:
            continue
        parent_ids = (parents,) if isinstance(parents, str) else parents
        assert parent_ids
        for parent_id in parent_ids:
            assert parent_id in revisions, (
                f"Migration {revision.revision} references missing parent {parent_id}"
            )
