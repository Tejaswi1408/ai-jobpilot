"""Index source-specific posting identifiers."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("job_sources", sa.Column("external_id", sa.String(150), nullable=True))
    op.create_index("ix_job_sources_platform_posting", "job_sources", ["platform", "external_id"])


def downgrade():
    op.drop_index("ix_job_sources_platform_posting", table_name="job_sources")
    op.drop_column("job_sources", "external_id")
