"""Beziehungsvergleich nach Re-Import wieder entfernt (03.12.2026).

0055 bleibt in der Kette, weil die folgenden Revisionen darauf aufsetzen; diese Revision entfernt ihre Tabellen.
"""

import importlib.util
from pathlib import Path

from alembic import op

revision = "0058_drop_relation_diffs"
down_revision = "0057_drop_session_status"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS relation_diffs")
    op.execute("DROP TABLE IF EXISTS relation_pairs")


def downgrade() -> None:
    path = Path(__file__).with_name("0055_relation_diffs.py")
    spec = importlib.util.spec_from_file_location("_codena_0055_relation_diffs", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.upgrade()
