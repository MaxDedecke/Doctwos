"""Status offen/erledigt an Chat-Sitzungen wieder entfernt (03.12.2026); das Paket (topic_id) bleibt."""

import sqlalchemy as sa
from alembic import op

revision = "0057_drop_session_status"
down_revision = "0056_drop_eval_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("chat_sessions", "status")


def downgrade() -> None:
    op.add_column(
        "chat_sessions",
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
    )
