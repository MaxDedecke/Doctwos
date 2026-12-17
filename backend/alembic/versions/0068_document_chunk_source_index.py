"""Index auf document_chunks.source_id: Dokumentstellen im Belegpaket werden nur in den Dokumentquellen gesucht."""

from alembic import op

revision = "0068_document_chunk_source_index"
down_revision = "0067_answer_themes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_document_chunks_source_id", "document_chunks", ["source_id"])


def downgrade() -> None:
    op.drop_index("ix_document_chunks_source_id", table_name="document_chunks")
