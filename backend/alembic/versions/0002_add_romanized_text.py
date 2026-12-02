"""Add romanized_text column to transcription_metadata.

Revision ID: 0002_add_romanized_text
Revises: 0001_initial_schema
Create Date: 2026-12-02 13:55:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_add_romanized_text"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("transcription_metadata", sa.Column("romanized_text", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("transcription_metadata", "romanized_text")
