"""Themen der Fragen in der Auswertung (E-30, O-415)."""

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = "0067_answer_themes"
down_revision = "0066_branding_mark_colors"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "answer_themes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("profile_key", sa.String(64), nullable=False),
        sa.Column("centroid", Vector(1024), nullable=False),
        sa.Column("label", sa.String(), nullable=True),
        sa.Column("suggested_topic", sa.String(), nullable=True),
        sa.Column(
            "topic_id", sa.Integer(), sa.ForeignKey("topics.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("labeled_questions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("labeled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_answer_themes_project_id", "answer_themes", ["project_id"])
    op.add_column(
        "answer_signals",
        sa.Column(
            "theme_id",
            sa.Integer(),
            sa.ForeignKey("answer_themes.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_answer_signals_theme_id", "answer_signals", ["theme_id"])


def downgrade() -> None:
    op.drop_index("ix_answer_signals_theme_id", table_name="answer_signals")
    op.drop_column("answer_signals", "theme_id")
    op.drop_index("ix_answer_themes_project_id", table_name="answer_themes")
    op.drop_table("answer_themes")
