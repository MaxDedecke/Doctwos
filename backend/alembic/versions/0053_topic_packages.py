"""Themen schachteln, Anfragen Themen und Status zuordnen, gespeicherte Abfragen (DRV-Abgleich S3, M2, M4, A3)."""

from alembic import op
import sqlalchemy as sa

revision = "0053_topic_packages"
down_revision = "0052_corporate_branding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "topics",
        sa.Column(
            "parent_id",
            sa.Integer(),
            sa.ForeignKey("topics.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_topics_parent_id", "topics", ["parent_id"])
    op.add_column(
        "chat_sessions",
        sa.Column(
            "topic_id", sa.Integer(), sa.ForeignKey("topics.id", ondelete="SET NULL"), nullable=True
        ),
    )
    op.add_column(
        "chat_sessions",
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
    )
    op.create_table(
        "saved_queries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "topic_id", sa.Integer(), sa.ForeignKey("topics.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column(
            "owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("filters", sa.JSON(), nullable=True),
        sa.Column("is_shared", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_saved_queries_id", "saved_queries", ["id"])
    op.create_index("ix_saved_queries_project_id", "saved_queries", ["project_id"])
    op.create_index("ix_saved_queries_topic_id", "saved_queries", ["topic_id"])


def downgrade() -> None:
    op.drop_table("saved_queries")
    op.drop_column("chat_sessions", "status")
    op.drop_column("chat_sessions", "topic_id")
    op.drop_index("ix_topics_parent_id", table_name="topics")
    op.drop_column("topics", "parent_id")
