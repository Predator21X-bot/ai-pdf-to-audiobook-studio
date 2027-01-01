"""Initial schema for books, chapters, jobs, exports, and playback_states.

Revision ID: 0001_initial_schema
Revises: None
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    book_status = postgresql.ENUM(
        "UPLOADED", "PREPARING", "REVIEW", "SYNTHESIZING", "READY", "FAILED",
        name="book_status",
        create_type=False,
    )
    section_type = postgresql.ENUM(
        "BODY_CHAPTER", "FRONT_MATTER", "BACK_MATTER",
        name="section_type",
        create_type=False,
    )
    chapter_audio_status = postgresql.ENUM(
        "PENDING", "SYNTHESIZING", "READY", "STALE", "FAILED",
        name="chapter_audio_status",
        create_type=False,
    )
    job_type = postgresql.ENUM(
        "PREPARE", "SYNTHESIZE_BOOK", "SYNTHESIZE_CHAPTER", "EXPORT",
        name="job_type",
        create_type=False,
    )
    job_status = postgresql.ENUM(
        "QUEUED", "RUNNING", "COMPLETED", "FAILED", "CANCELLED",
        name="job_status",
        create_type=False,
    )
    export_format = postgresql.ENUM(
        "M4B", "MP3_ZIP",
        name="export_format",
        create_type=False,
    )

    bind = op.get_bind()
    for enum_type in (
        book_status,
        section_type,
        chapter_audio_status,
        job_type,
        job_status,
        export_format,
    ):
        enum_type.create(bind, checkfirst=True)

    op.create_table(
        "books",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("author", sa.String(length=256), nullable=True),
        sa.Column("status", book_status, nullable=False, server_default="UPLOADED"),
        sa.Column("source_pdf_path", sa.String(length=1024), nullable=False),
        sa.Column("cover_image_path", sa.String(length=1024), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("voice_id", sa.String(length=128), nullable=False, server_default="af_heart"),
        sa.Column("speech_rate", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "chapters",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("book_id", sa.Uuid(), sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("order_index", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("section_type", section_type, nullable=False, server_default="BODY_CHAPTER"),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("start_page", sa.Integer(), nullable=True),
        sa.Column("end_page", sa.Integer(), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("cleaned_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("cleaning_report", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("audio_status", chapter_audio_status, nullable=False, server_default="PENDING"),
        sa.Column("audio_path", sa.String(length=1024), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_chapters_book_id", "chapters", ["book_id"])

    op.create_table(
        "jobs",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("book_id", sa.Uuid(), sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("celery_task_id", sa.String(length=255), nullable=True),
        sa.Column("job_type", job_type, nullable=False),
        sa.Column("status", job_status, nullable=False, server_default="QUEUED"),
        sa.Column("progress_pct", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("current_stage", sa.String(length=255), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_jobs_book_id", "jobs", ["book_id"])
    op.create_index("ix_jobs_celery_task_id", "jobs", ["celery_task_id"])

    op.create_table(
        "exports",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("book_id", sa.Uuid(), sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("format", export_format, nullable=False),
        sa.Column("file_path", sa.String(length=1024), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("is_stale", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_exports_book_id", "exports", ["book_id"])

    op.create_table(
        "playback_states",
        sa.Column("book_id", sa.Uuid(), sa.ForeignKey("books.id", ondelete="CASCADE"), primary_key=True, nullable=False),
        sa.Column("current_chapter_id", sa.Uuid(), sa.ForeignKey("chapters.id", ondelete="SET NULL"), nullable=True),
        sa.Column("position_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("playback_speed", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("playback_states")
    op.drop_index("ix_exports_book_id", table_name="exports")
    op.drop_table("exports")
    op.drop_index("ix_jobs_celery_task_id", table_name="jobs")
    op.drop_index("ix_jobs_book_id", table_name="jobs")
    op.drop_table("jobs")
    op.drop_index("ix_chapters_book_id", table_name="chapters")
    op.drop_table("chapters")
    op.drop_table("books")

    bind = op.get_bind()
    for enum_name in (
        "export_format",
        "job_status",
        "job_type",
        "chapter_audio_status",
        "section_type",
        "book_status",
    ):
        postgresql.ENUM(name=enum_name).drop(bind, checkfirst=True)
