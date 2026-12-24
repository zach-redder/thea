from thea_db.models import environment, identity, public, thea, wardrobe  # noqa: F401
from thea_db.models.base import Base
from thea_db.repositories import memory_repo


def test_every_schema_from_the_registry_has_models() -> None:
    schemas = {table.schema for table in Base.metadata.tables.values()}

    assert {"public", "thea", "identity", "wardrobe", "environment"} <= schemas


def test_embeddings_match_the_1024_dim_convention() -> None:
    # ADR 0012: Voyage voyage-4 family, 1024-d; every embedding column uses one size.

    memories = Base.metadata.tables["thea.memories"]

    assert getattr(memories.c.embedding.type, "dim", None) == memory_repo.EMBEDDING_DIM == 1024
    dims = {getattr(t.c.embedding.type, "dim", None) for t in Base.metadata.tables.values() if "embedding" in t.c}
    assert dims == {1024}
