"""서류를 지워도 AI 호출 기록이 남게 한다."""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("extraction_runs", "document_id", nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM extraction_runs WHERE document_id IS NULL")
    op.alter_column("extraction_runs", "document_id", nullable=False)
