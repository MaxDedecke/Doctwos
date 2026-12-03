"""Beziehungsstand je Projekt und Vergleich mit dem vorigen Import (DRV-Abgleich S6)."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0055_relation_diffs"
down_revision = "0054_eval_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "relation_pairs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_key", sa.Integer(), nullable=False),
        sa.Column("sp", sa.Integer(), nullable=False),
        sa.Column("ss", sa.Integer(), nullable=False),
        sa.Column("sf", sa.String(), nullable=False),
        sa.Column("dp", sa.Integer(), nullable=False),
        sa.Column("ds", sa.Integer(), nullable=False),
        sa.Column("df", sa.String(), nullable=False),
        sa.Column("edge_count", sa.Integer(), nullable=False),
        sa.Column("types", postgresql.ARRAY(sa.String()), nullable=False),
    )
    op.create_index("ix_relation_pairs_project", "relation_pairs", ["project_key"])
    op.create_table(
        "relation_diffs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("changes", sa.JSON(), nullable=False),
    )
    op.create_index("ix_relation_diffs_project_id", "relation_diffs", ["project_id"])


def downgrade() -> None:
    op.drop_table("relation_diffs")
    op.drop_table("relation_pairs")
