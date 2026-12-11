"""Nutzer: gespeicherter Schlüssel des prozeduralen Avatars.

Bestehende Konten bekommen ihren Benutzernamen als Schlüssel – genau das Muster, das Sidebar und Chat bisher
aus dem Namen berechnet haben. Neue Konten setzt das Modell beim Anlegen.
"""

from alembic import op
import sqlalchemy as sa

revision = "0060_user_avatar_seed"
down_revision = "0059_license_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("avatar_seed", sa.String(), nullable=True))
    op.execute("UPDATE users SET avatar_seed = username WHERE avatar_seed IS NULL")
    op.alter_column("users", "avatar_seed", nullable=False)


def downgrade() -> None:
    op.drop_column("users", "avatar_seed")
