"""Verlauf des Codena-Zeichens im Menü als Kundenbranding (16.12.2026)."""

from alembic import op
import sqlalchemy as sa

revision = "0066_branding_mark_colors"
down_revision = "0065_answer_gap_checks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("corporate_branding", sa.Column("mark_color_start", sa.String(7), nullable=True))
    op.add_column("corporate_branding", sa.Column("mark_color_end", sa.String(7), nullable=True))


def downgrade() -> None:
    op.drop_column("corporate_branding", "mark_color_end")
    op.drop_column("corporate_branding", "mark_color_start")
