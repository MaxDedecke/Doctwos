"""Verknüpfungen: manuell gewählte Zeile je Seite (Code-Zeile in der Entity, Zeile im Dokumentabschnitt).

Bestehende Verknüpfungen bleiben ohne Zeile und meinen wie bisher die ganze Entity bzw. den ganzen Abschnitt.
"""

from alembic import op
import sqlalchemy as sa

revision = "0061_link_lines"
down_revision = "0060_user_avatar_seed"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("entity_doc_links", sa.Column("entity_line", sa.Integer(), nullable=True))
    op.add_column("entity_doc_links", sa.Column("doc_line", sa.Integer(), nullable=True))
    op.add_column("knowledge_links", sa.Column("source_a_line", sa.Integer(), nullable=True))
    op.add_column("knowledge_links", sa.Column("source_b_line", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("knowledge_links", "source_b_line")
    op.drop_column("knowledge_links", "source_a_line")
    op.drop_column("entity_doc_links", "doc_line")
    op.drop_column("entity_doc_links", "entity_line")
