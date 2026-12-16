"""Favicon der angebundenen Instanz je Wissensquelle (Jira, Confluence, GitLab …), beim Sync geladen."""

from alembic import op
import sqlalchemy as sa

revision = "0063_source_instance_icon"
down_revision = "0062_bot_conversations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("knowledge_sources", sa.Column("instance_icon", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("knowledge_sources", "instance_icon")
