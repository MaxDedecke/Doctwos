"""Auswertung der Antworten (E-30): Signale, Lückengruppen, Einstellungen, Recht „Auswertung“."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from pgvector.sqlalchemy import Vector

revision = "0064_answer_analytics"
down_revision = "0063_source_instance_icon"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "answer_analytics_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("retention_days", sa.Integer(), nullable=False, server_default="90"),
        sa.Column("min_group_size", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("minutes_per_answer", sa.Integer(), nullable=False, server_default="5"),
        sa.Column(
            "updated_by_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "analytics_viewers",
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "granted_by_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "answer_gaps",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("profile_key", sa.String(64), nullable=False),
        sa.Column("centroid", Vector(1024), nullable=False),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column(
            "insight_id",
            sa.Integer(),
            sa.ForeignKey("insights.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "status_changed_by_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "last_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_answer_gaps_project_id", "answer_gaps", ["project_id"])
    op.create_table(
        "answer_signals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "chat_message_id",
            sa.Integer(),
            sa.ForeignKey("chat_messages.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("channel", sa.String(20), nullable=False, server_default="web"),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "topic_id", sa.Integer(), sa.ForeignKey("topics.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("chat_mode", sa.String(20), nullable=True),
        sa.Column("intent", sa.String(20), nullable=False, server_default="other"),
        sa.Column("retrieval_used", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("cited_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("citations_rejected", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("index_stale", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column(
            "gap_kinds", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("feedback", sa.String(10), nullable=True),
        sa.Column("feedback_reason", sa.String(40), nullable=True),
        sa.Column("retried", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("actor_key", sa.String(32), nullable=True),
        sa.Column("question", sa.String(), nullable=True),
        sa.Column("embedding", Vector(1024), nullable=True),
        sa.Column("profile_key", sa.String(64), nullable=True),
        sa.Column(
            "gap_id",
            sa.Integer(),
            sa.ForeignKey("answer_gaps.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("anonymized_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_answer_signals_created", "answer_signals", ["created_at"])
    op.create_index(
        "ix_answer_signals_project_created", "answer_signals", ["project_id", "created_at"]
    )
    op.create_index("ix_answer_signals_gap", "answer_signals", ["gap_id"])


def downgrade() -> None:
    op.drop_table("answer_signals")
    op.drop_index("ix_answer_gaps_project_id", table_name="answer_gaps")
    op.drop_table("answer_gaps")
    op.drop_table("analytics_viewers")
    op.drop_table("answer_analytics_settings")
