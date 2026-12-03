"""Require canonical lowercase user email values.

Revision ID: 0003_lowercase_user_email
Revises: 0002_auth_sessions
"""

from alembic import op


revision = "0003_lowercase_user_email"
down_revision = "0002_auth_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_users_email_lowercase", "users", "email = lower(email)"
    )


def downgrade() -> None:
    op.drop_constraint("ck_users_email_lowercase", "users", type_="check")
