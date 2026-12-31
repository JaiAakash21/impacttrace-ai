"""Allow descriptive replay attempt IDs and matching foreign keys.

SQLite does not enforce varchar lengths. PostgreSQL does, so controlled
execution first exposed this issue during container validation.
"""
import sqlalchemy as sa
from alembic import op

revision = "4d6a92b713ef"
down_revision = "3f7d8e2465b2"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_bind().dialect.name == "postgresql":
        for table, column in (
            ("observations", "attempt_id"),
            ("trace_steps", "attempt_id"),
            ("execution_attempts", "id"),
        ):
            op.alter_column(table, column, existing_type=sa.String(64), type_=sa.String(512))


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        too_long = op.get_bind().execute(sa.text(
            "SELECT count(*) FROM execution_attempts WHERE length(id) > 64"
        )).scalar()
        if too_long:
            raise RuntimeError("Cannot shrink attempt IDs while longer evidence IDs exist.")
        for table, column in (
            ("observations", "attempt_id"),
            ("trace_steps", "attempt_id"),
            ("execution_attempts", "id"),
        ):
            op.alter_column(table, column, existing_type=sa.String(512), type_=sa.String(64))
