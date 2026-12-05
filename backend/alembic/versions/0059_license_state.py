"""Testlizenz: eingespielte Lizenzdatei und Uhrmarke gegen zurückgestellte Systemzeit."""

from alembic import op
import sqlalchemy as sa

revision = "0059_license_state"
down_revision = "0058_drop_relation_diffs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "license_state",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("license_text", sa.Text(), nullable=True),
        sa.Column("installed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "installed_by_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("clock_high_water", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("license_state")
