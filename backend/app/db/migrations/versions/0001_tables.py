"""표 6개를 만든다."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "doc_type",
            sa.Enum(
                "purchase_order",
                "delivery_statement",
                name="doc_type",
                native_enum=False,
                create_constraint=True,
                length=30,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "PROCESSING",
                "EXTRACTED",
                "FAILED",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=30,
            ),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("original_name", sa.Text(), nullable=False),
        sa.Column("stored_name", sa.Text(), nullable=False),
        sa.Column("content_type", sa.String(length=50), nullable=False),
        sa.Column("document_no", sa.Text(), nullable=True),
        sa.Column("order_no", sa.Text(), nullable=True),
        sa.Column("document_date", sa.Text(), nullable=True),
        sa.Column("supplier", sa.Text(), nullable=True),
        sa.Column("buyer", sa.Text(), nullable=True),
        sa.Column("supply_amount", sa.Numeric(), nullable=True),
        sa.Column("tax_amount", sa.Numeric(), nullable=True),
        sa.Column("total_amount", sa.Numeric(), nullable=True),
        sa.Column("corrected_supply_amount", sa.Numeric(), nullable=True),
        sa.Column("corrected_tax_amount", sa.Numeric(), nullable=True),
        sa.Column("corrected_total_amount", sa.Numeric(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_documents")),
        sa.UniqueConstraint("stored_name", name=op.f("uq_documents_stored_name")),
    )
    op.create_index(op.f("ix_documents_order_no"), "documents", ["order_no"], unique=False)
    op.create_table(
        "document_lines",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("item_name", sa.Text(), nullable=True),
        sa.Column("spec", sa.Text(), nullable=True),
        sa.Column("quantity", sa.Numeric(), nullable=True),
        sa.Column("unit", sa.Text(), nullable=True),
        sa.Column("unit_price", sa.Numeric(), nullable=True),
        sa.Column("amount", sa.Numeric(), nullable=True),
        sa.Column("corrected_item_name", sa.Text(), nullable=True),
        sa.Column("corrected_spec", sa.Text(), nullable=True),
        sa.Column("corrected_quantity", sa.Numeric(), nullable=True),
        sa.Column("corrected_unit", sa.Text(), nullable=True),
        sa.Column("corrected_unit_price", sa.Numeric(), nullable=True),
        sa.Column("corrected_amount", sa.Numeric(), nullable=True),
        sa.CheckConstraint("position >= 1", name=op.f("ck_document_lines_position")),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], name=op.f("fk_document_lines_document_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_lines")),
        sa.UniqueConstraint("document_id", "position", name=op.f("uq_document_lines_document_id")),
    )
    op.create_table(
        "extraction_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.String(length=20), nullable=False),
        sa.Column(
            "response", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("seconds", sa.Double(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], name=op.f("fk_extraction_runs_document_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_extraction_runs")),
    )
    op.create_index(
        op.f("ix_extraction_runs_document_id"), "extraction_runs", ["document_id"], unique=False
    )
    op.create_table(
        "reconciliations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("statement_id", sa.Integer(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "WAITING",
                "PROCESSING",
                "NEEDS_REVIEW",
                "MATCHED",
                "COMPLETED",
                "FAILED",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=30,
            ),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("rules_version", sa.String(length=20), nullable=True),
        sa.Column("embedding_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(completed_at IS NOT NULL) = (status = 'COMPLETED')",
            name=op.f("ck_reconciliations_completed"),
        ),
        sa.CheckConstraint(
            "(statement_id IS NULL) = (status = 'WAITING')", name=op.f("ck_reconciliations_waiting")
        ),
        sa.CheckConstraint(
            "order_id <> statement_id", name=op.f("ck_reconciliations_two_documents")
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["documents.id"], name=op.f("fk_reconciliations_order_id")
        ),
        sa.ForeignKeyConstraint(
            ["statement_id"], ["documents.id"], name=op.f("fk_reconciliations_statement_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reconciliations")),
        sa.UniqueConstraint("order_id", "statement_id", name=op.f("uq_reconciliations_order_id")),
    )
    op.create_index(
        op.f("ix_reconciliations_statement_id"), "reconciliations", ["statement_id"], unique=False
    )
    op.create_table(
        "reconciliation_lines",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("reconciliation_id", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "RESULT",
                "CANDIDATE",
                "DOCUMENT",
                name="kind",
                native_enum=False,
                create_constraint=True,
                length=30,
            ),
            nullable=False,
        ),
        sa.Column("order_line_id", sa.Integer(), nullable=True),
        sa.Column("statement_line_id", sa.Integer(), nullable=True),
        sa.Column("document_id", sa.Integer(), nullable=True),
        sa.Column(
            "codes",
            postgresql.ARRAY(
                sa.Enum(
                    "MATCH",
                    "QTY_DIFF",
                    "PRICE_DIFF",
                    "MISSING",
                    "EXTRA",
                    "UNIT_CHECK",
                    "AMOUNT_ERROR",
                    name="code",
                    native_enum=False,
                    length=30,
                )
            ),
            nullable=False,
        ),
        sa.Column("unchecked", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("similarity", sa.Double(), nullable=True),
        sa.Column(
            "linked_by",
            sa.Enum(
                "AUTO",
                "MANUAL",
                name="linked_by",
                native_enum=False,
                create_constraint=True,
                length=30,
            ),
            nullable=True,
        ),
        sa.Column("quantity_diff", sa.Numeric(), nullable=True),
        sa.Column("unit_price_diff", sa.Numeric(), nullable=True),
        sa.Column(
            "amount_check",
            sa.Enum(
                "line_amount",
                "supply_sum",
                "total",
                "tax",
                name="amount_check",
                native_enum=False,
                create_constraint=True,
                length=30,
            ),
            nullable=True,
        ),
        sa.Column("expected", sa.Numeric(), nullable=True),
        sa.Column("actual", sa.Numeric(), nullable=True),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "CASE kind WHEN 'RESULT' THEN document_id IS NULL AND (order_line_id IS NOT NULL OR statement_line_id IS NOT NULL) WHEN 'CANDIDATE' THEN document_id IS NULL AND order_line_id IS NOT NULL AND statement_line_id IS NOT NULL ELSE document_id IS NOT NULL AND order_line_id IS NULL AND statement_line_id IS NULL END",
            name=op.f("ck_reconciliation_lines_target"),
        ),
        sa.CheckConstraint(
            "codes <@ ARRAY['MATCH', 'QTY_DIFF', 'PRICE_DIFF', 'MISSING', 'EXTRA', 'UNIT_CHECK', 'AMOUNT_ERROR']::varchar[]",
            name=op.f("ck_reconciliation_lines_codes"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], name=op.f("fk_reconciliation_lines_document_id")
        ),
        sa.ForeignKeyConstraint(
            ["order_line_id"],
            ["document_lines.id"],
            name=op.f("fk_reconciliation_lines_order_line_id"),
        ),
        sa.ForeignKeyConstraint(
            ["reconciliation_id"],
            ["reconciliations.id"],
            name=op.f("fk_reconciliation_lines_reconciliation_id"),
        ),
        sa.ForeignKeyConstraint(
            ["statement_line_id"],
            ["document_lines.id"],
            name=op.f("fk_reconciliation_lines_statement_line_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reconciliation_lines")),
    )
    op.create_index(
        op.f("ix_reconciliation_lines_reconciliation_id"),
        "reconciliation_lines",
        ["reconciliation_id"],
        unique=False,
    )
    op.create_table(
        "reviews",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("reconciliation_line_id", sa.Integer(), nullable=False),
        sa.Column(
            "action",
            sa.Enum(
                "APPROVE",
                "CORRECT",
                "INQUIRE",
                "LINK",
                "REJECT",
                name="action",
                native_enum=False,
                create_constraint=True,
                length=30,
            ),
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "before", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "after", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["reconciliation_line_id"],
            ["reconciliation_lines.id"],
            name=op.f("fk_reviews_reconciliation_line_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reviews")),
    )
    op.create_index(
        op.f("ix_reviews_reconciliation_line_id"),
        "reviews",
        ["reconciliation_line_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_reviews_reconciliation_line_id"), table_name="reviews")
    op.drop_table("reviews")
    op.drop_index(
        op.f("ix_reconciliation_lines_reconciliation_id"), table_name="reconciliation_lines"
    )
    op.drop_table("reconciliation_lines")
    op.drop_index(op.f("ix_reconciliations_statement_id"), table_name="reconciliations")
    op.drop_table("reconciliations")
    op.drop_index(op.f("ix_extraction_runs_document_id"), table_name="extraction_runs")
    op.drop_table("extraction_runs")
    op.drop_table("document_lines")
    op.drop_index(op.f("ix_documents_order_no"), table_name="documents")
    op.drop_table("documents")
