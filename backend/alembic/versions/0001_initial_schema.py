"""Initial schema.

The single baseline for Capo's database. It creates the whole schema in one
step, so a fresh install has exactly one migration to apply.

Revision ID: 0001_initial
Revises:
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Enum types are shared across tables (``priority`` backs two columns), so each
# is created once by hand and referenced with ``create_type=False``. Letting the
# column definitions create them would emit CREATE TYPE twice for ``priority``.
app_complexity_enum = postgresql.ENUM('low', 'medium', 'high', name='app_complexity', create_type=False)
coverage_status_enum = postgresql.ENUM('not_started', 'in_progress', 'completed', 'blocked', 'not_applicable', name='coverage_status', create_type=False)
credential_type_enum = postgresql.ENUM('local', 'oidc', name='credential_type', create_type=False)
engagement_role_enum = postgresql.ENUM('lead', 'member', name='engagement_role', create_type=False)
engagement_status_enum = postgresql.ENUM('planning', 'active', 'on_hold', 'completed', 'cancelled', name='engagement_status', create_type=False)
engagement_type_enum = postgresql.ENUM('web_app', 'mobile_app', 'api', 'external_network', 'internal_network', 'cloud', 'wireless', 'thick_client', 'social_engineering', 'physical', 'red_team', name='engagement_type', create_type=False)
priority_enum = postgresql.ENUM('info', 'low', 'medium', 'high', 'critical', name='priority', create_type=False)
user_role_enum = postgresql.ENUM('root', 'admin', 'lead', 'consultant', name='user_role', create_type=False)


def upgrade() -> None:
    bind = op.get_bind()
    app_complexity_enum.create(bind, checkfirst=False)
    coverage_status_enum.create(bind, checkfirst=False)
    credential_type_enum.create(bind, checkfirst=False)
    engagement_role_enum.create(bind, checkfirst=False)
    engagement_status_enum.create(bind, checkfirst=False)
    engagement_type_enum.create(bind, checkfirst=False)
    priority_enum.create(bind, checkfirst=False)
    user_role_enum.create(bind, checkfirst=False)

    op.create_table('audit_log',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('event_type', sa.VARCHAR(length=64), nullable=False),
    sa.Column('actor_user_id', sa.UUID(), nullable=True),
    sa.Column('actor_email', sa.VARCHAR(length=320), nullable=True),
    sa.Column('actor_name', sa.VARCHAR(length=255), nullable=True),
    sa.Column('target_user_id', sa.UUID(), nullable=True),
    sa.Column('target_email', sa.VARCHAR(length=320), nullable=True),
    sa.Column('target_name', sa.VARCHAR(length=255), nullable=True),
    sa.Column('outcome', sa.VARCHAR(length=16), nullable=True),
    sa.Column('source_ip', sa.VARCHAR(length=64), nullable=True),
    sa.Column('detail', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name='audit_log_pkey')
    )
    op.create_index('ix_audit_log_actor_user_id', 'audit_log', ['actor_user_id'], unique=False)
    op.create_index('ix_audit_log_created_at', 'audit_log', ['created_at'], unique=False)
    op.create_index('ix_audit_log_event_type', 'audit_log', ['event_type'], unique=False)
    op.create_table('instance_config',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('company', sa.VARCHAR(length=255), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('notes_policy_enabled', sa.BOOLEAN(), server_default=sa.text('true'), nullable=False),
    sa.Column('allowed_registration_domains', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('allowed_registration_emails', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.CheckConstraint('id = 1', name='ck_instance_config_singleton'),
    sa.PrimaryKeyConstraint('id', name='instance_config_pkey')
    )
    op.create_table('methodologies',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('name', sa.VARCHAR(length=255), nullable=False),
    sa.Column('version', sa.VARCHAR(length=50), nullable=False),
    sa.Column('description', sa.TEXT(), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name='methodologies_pkey'),
    sa.UniqueConstraint('name', 'version', name='uq_methodology_name_version')
    )
    op.create_index('ix_methodologies_name', 'methodologies', ['name'], unique=False)
    op.create_table('users',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('name', sa.VARCHAR(length=255), nullable=False),
    sa.Column('role', user_role_enum, server_default=sa.text("'consultant'::user_role"), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('is_verified', sa.BOOLEAN(), server_default=sa.text('false'), nullable=False),
    sa.Column('token_version', sa.INTEGER(), server_default=sa.text('0'), nullable=False),
    sa.PrimaryKeyConstraint('id', name='users_pkey')
    )
    op.create_index('ix_users_name', 'users', ['name'], unique=False)
    op.create_table('credentials',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('type', credential_type_enum, nullable=False),
    sa.Column('identifier', sa.VARCHAR(length=320), nullable=False),
    sa.Column('secret', sa.VARCHAR(length=512), nullable=True),
    sa.Column('provider', sa.VARCHAR(length=255), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='credentials_user_id_fkey', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name='credentials_pkey'),
    sa.UniqueConstraint('type', 'identifier', name='uq_credential_type_identifier')
    )
    op.create_index('ix_credentials_identifier', 'credentials', ['identifier'], unique=False)
    op.create_index('ix_credentials_user_id', 'credentials', ['user_id'], unique=False)
    op.create_table('email_verification_tokens',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('token_hash', sa.VARCHAR(length=64), nullable=False),
    sa.Column('expires_at', postgresql.TIMESTAMP(timezone=True), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='email_verification_tokens_user_id_fkey', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name='email_verification_tokens_pkey'),
    sa.UniqueConstraint('token_hash', name='uq_email_verification_token_hash'),
    sa.UniqueConstraint('user_id', name='uq_email_verification_user')
    )
    op.create_index('ix_email_verification_tokens_token_hash', 'email_verification_tokens', ['token_hash'], unique=False)
    op.create_index('ix_email_verification_tokens_user_id', 'email_verification_tokens', ['user_id'], unique=False)
    op.create_table('engagements',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('client_name', sa.VARCHAR(length=255), nullable=False),
    sa.Column('engagement_type', engagement_type_enum, nullable=False),
    sa.Column('scope', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.Column('start_date', sa.DATE(), nullable=True),
    sa.Column('end_date', sa.DATE(), nullable=True),
    sa.Column('status', engagement_status_enum, server_default=sa.text("'planning'::engagement_status"), nullable=False),
    sa.Column('time_budget', sa.INTEGER(), nullable=True),
    sa.Column('coverage_goal', sa.INTEGER(), nullable=True),
    sa.Column('app_complexity', app_complexity_enum, nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_by', sa.UUID(), nullable=True),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='fk_engagements_created_by_users', ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name='engagements_pkey')
    )
    op.create_index('ix_engagements_client_name', 'engagements', ['client_name'], unique=False)
    op.create_index('ix_engagements_created_by', 'engagements', ['created_by'], unique=False)
    op.create_index('ix_engagements_status', 'engagements', ['status'], unique=False)
    op.create_table('notes_policy_acknowledgments',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=True),
    sa.Column('policy_version', sa.VARCHAR(length=32), nullable=False),
    sa.Column('policy_text', sa.TEXT(), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('user_email', sa.VARCHAR(length=320), nullable=True),
    sa.Column('user_name', sa.VARCHAR(length=255), nullable=True),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='notes_policy_acknowledgments_user_id_fkey', ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name='notes_policy_acknowledgments_pkey'),
    sa.UniqueConstraint('user_id', 'policy_version', name='uq_notes_ack_user_version')
    )
    op.create_index('ix_notes_policy_acknowledgments_user_id', 'notes_policy_acknowledgments', ['user_id'], unique=False)
    op.create_table('password_reset_tokens',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('token_hash', sa.VARCHAR(length=64), nullable=False),
    sa.Column('expires_at', postgresql.TIMESTAMP(timezone=True), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='password_reset_tokens_user_id_fkey', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name='password_reset_tokens_pkey'),
    sa.UniqueConstraint('token_hash', name='uq_password_reset_token_hash'),
    sa.UniqueConstraint('user_id', name='uq_password_reset_user')
    )
    op.create_index('ix_password_reset_tokens_token_hash', 'password_reset_tokens', ['token_hash'], unique=False)
    op.create_index('ix_password_reset_tokens_user_id', 'password_reset_tokens', ['user_id'], unique=False)
    op.create_table('test_cases',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('methodology_id', sa.UUID(), nullable=False),
    sa.Column('category', sa.VARCHAR(length=255), nullable=False),
    sa.Column('name', sa.VARCHAR(length=512), nullable=False),
    sa.Column('description', sa.TEXT(), nullable=True),
    sa.Column('reference_url', sa.VARCHAR(length=1024), nullable=True),
    sa.Column('base_priority', priority_enum, server_default=sa.text("'medium'::priority"), nullable=False),
    sa.Column('compliance_mappings', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('external_id', sa.VARCHAR(length=64), nullable=True),
    sa.Column('category_order', sa.INTEGER(), server_default=sa.text('0'), nullable=False),
    sa.Column('order_index', sa.INTEGER(), server_default=sa.text('0'), nullable=False),
    sa.ForeignKeyConstraint(['methodology_id'], ['methodologies.id'], name='test_cases_methodology_id_fkey', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name='test_cases_pkey'),
    sa.UniqueConstraint('methodology_id', 'external_id', name='uq_test_case_methodology_external_id')
    )
    op.create_index('ix_test_cases_category', 'test_cases', ['category'], unique=False)
    op.create_index('ix_test_cases_external_id', 'test_cases', ['external_id'], unique=False)
    op.create_index('ix_test_cases_methodology_id', 'test_cases', ['methodology_id'], unique=False)
    op.create_table('coverage_items',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('engagement_id', sa.UUID(), nullable=False),
    sa.Column('test_case_id', sa.UUID(), nullable=False),
    sa.Column('assigned_to', sa.UUID(), nullable=True),
    sa.Column('status', coverage_status_enum, server_default=sa.text("'not_started'::coverage_status"), nullable=False),
    sa.Column('notes', sa.TEXT(), nullable=True),
    sa.Column('adjusted_priority', priority_enum, nullable=True),
    sa.Column('chaining_flag', sa.BOOLEAN(), server_default=sa.text('false'), nullable=False),
    sa.Column('timestamp', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['assigned_to'], ['users.id'], name='coverage_items_assigned_to_fkey', ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['engagement_id'], ['engagements.id'], name='coverage_items_engagement_id_fkey', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['test_case_id'], ['test_cases.id'], name='coverage_items_test_case_id_fkey', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name='coverage_items_pkey'),
    sa.UniqueConstraint('engagement_id', 'test_case_id', name='uq_coverage_engagement_test_case')
    )
    op.create_index('ix_coverage_items_assigned_to', 'coverage_items', ['assigned_to'], unique=False)
    op.create_index('ix_coverage_items_engagement_id', 'coverage_items', ['engagement_id'], unique=False)
    op.create_index('ix_coverage_items_status', 'coverage_items', ['status'], unique=False)
    op.create_index('ix_coverage_items_test_case_id', 'coverage_items', ['test_case_id'], unique=False)
    op.create_table('engagement_members',
    sa.Column('engagement_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('role', engagement_role_enum, server_default=sa.text("'member'::engagement_role"), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('is_manager', sa.BOOLEAN(), server_default=sa.text('false'), nullable=False),
    sa.ForeignKeyConstraint(['engagement_id'], ['engagements.id'], name='engagement_members_engagement_id_fkey', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='engagement_members_user_id_fkey', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('engagement_id', 'user_id', name='engagement_members_pkey')
    )
    op.create_table('test_case_chains',
    sa.Column('source_test_case_id', sa.UUID(), nullable=False),
    sa.Column('chained_test_case_id', sa.UUID(), nullable=False),
    sa.Column('rationale', sa.TEXT(), nullable=True),
    sa.ForeignKeyConstraint(['chained_test_case_id'], ['test_cases.id'], name='test_case_chains_chained_test_case_id_fkey', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['source_test_case_id'], ['test_cases.id'], name='test_case_chains_source_test_case_id_fkey', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('source_test_case_id', 'chained_test_case_id', name='test_case_chains_pkey')
    )
    op.create_table('coverage_item_links',
    sa.Column('coverage_item_id', sa.UUID(), nullable=False),
    sa.Column('linked_coverage_item_id', sa.UUID(), nullable=False),
    sa.ForeignKeyConstraint(['coverage_item_id'], ['coverage_items.id'], name='coverage_item_links_coverage_item_id_fkey', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['linked_coverage_item_id'], ['coverage_items.id'], name='coverage_item_links_linked_coverage_item_id_fkey', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('coverage_item_id', 'linked_coverage_item_id', name='coverage_item_links_pkey')
    )
    # ### end Alembic commands ###


def downgrade() -> None:
    bind = op.get_bind()
    op.drop_table('coverage_item_links')
    op.drop_table('test_case_chains')
    op.drop_table('engagement_members')
    op.drop_table('coverage_items')
    op.drop_table('test_cases')
    op.drop_table('password_reset_tokens')
    op.drop_table('notes_policy_acknowledgments')
    op.drop_table('engagements')
    op.drop_table('email_verification_tokens')
    op.drop_table('credentials')
    op.drop_table('users')
    op.drop_table('methodologies')
    op.drop_table('instance_config')
    op.drop_table('audit_log')
    user_role_enum.drop(bind, checkfirst=False)
    priority_enum.drop(bind, checkfirst=False)
    engagement_type_enum.drop(bind, checkfirst=False)
    engagement_status_enum.drop(bind, checkfirst=False)
    engagement_role_enum.drop(bind, checkfirst=False)
    credential_type_enum.drop(bind, checkfirst=False)
    coverage_status_enum.drop(bind, checkfirst=False)
    app_complexity_enum.drop(bind, checkfirst=False)
