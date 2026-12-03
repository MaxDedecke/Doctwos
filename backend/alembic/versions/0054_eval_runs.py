"""Prüffragen und Prüfläufe je KI-Profil (DRV-Abgleich M6, M10)."""

from alembic import op
import sqlalchemy as sa

revision = "0054_eval_runs"
down_revision = "0053_topic_packages"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "eval_questions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("checks", sa.JSON(), nullable=False),
        sa.Column("reference_answer", sa.Text(), nullable=True),
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_eval_questions_id", "eval_questions", ["id"])
    op.create_index("ix_eval_questions_project_id", "eval_questions", ["project_id"])
    op.create_table(
        "eval_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "profile_id",
            sa.Integer(),
            sa.ForeignKey("ai_profiles.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("profile_name", sa.String(120), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column(
            "started_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("results", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="running"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_eval_runs_id", "eval_runs", ["id"])
    op.create_index("ix_eval_runs_project_id", "eval_runs", ["project_id"])


def downgrade() -> None:
    op.drop_table("eval_runs")
    op.drop_table("eval_questions")
