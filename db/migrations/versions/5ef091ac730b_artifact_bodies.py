"""Store private evidence bytes in the database for diskless deployments."""
import sqlalchemy as sa
from alembic import op

revision = "5ef091ac730b"
down_revision = "4d6a92b713ef"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("artifact_bodies", sa.Column("key", sa.Text(), primary_key=True),
                    sa.Column("body", sa.LargeBinary(), nullable=False))


def downgrade():
    op.drop_table("artifact_bodies")
