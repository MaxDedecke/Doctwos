"""Prüffragen und Prüfläufe wieder entfernt (Auswahltest zurückgebaut am 03.12.2026).

0054 bleibt in der Kette, weil 0055 darauf aufsetzt; diese Revision entfernt ihre Tabellen.
"""

import importlib.util
from pathlib import Path

from alembic import op

revision = "0056_drop_eval_runs"
down_revision = "0055_relation_diffs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS eval_runs")
    op.execute("DROP TABLE IF EXISTS eval_questions")


def downgrade() -> None:
    path = Path(__file__).with_name("0054_eval_runs.py")
    spec = importlib.util.spec_from_file_location("_codena_0054_eval_runs", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.upgrade()
