"""서류에 주인 표시를 더한다."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("owner", sa.String(length=64), nullable=True))
    op.create_index(op.f("ix_documents_owner"), "documents", ["owner"])


def downgrade() -> None:
    op.drop_index(op.f("ix_documents_owner"), table_name="documents")
    op.drop_column("documents", "owner")
