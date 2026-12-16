"""Nachprüfung von Lücken der Auswertung (E-30, O-417): eingefrorene Prüffragen und Prüfantworten."""

from alembic import op
import sqlalchemy as sa

revision = "0065_answer_gap_checks"
down_revision = "0064_answer_analytics"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "answer_gaps", sa.Column("check_started_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("answer_gaps", sa.Column("check_questions", sa.String(), nullable=True))
    op.add_column(
        "answer_signals",
        sa.Column(
            "check_gap_id",
            sa.Integer(),
            sa.ForeignKey("answer_gaps.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_answer_signals_check_gap_id", "answer_signals", ["check_gap_id"])


def downgrade() -> None:
    op.drop_index("ix_answer_signals_check_gap_id", table_name="answer_signals")
    op.drop_column("answer_signals", "check_gap_id")
    op.drop_column("answer_gaps", "check_questions")
    op.drop_column("answer_gaps", "check_started_at")
