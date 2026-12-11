"""add_roles_decisions_audit_and_training

Revision ID: 2d8e4b5a1c0f
Revises: 1cffa01dcfac
Create Date: 2026-10-17 11:40:00.000000

"""
from typing import Sequence, Union
import datetime as dt

from alembic import op
import sqlalchemy as sa


revision: str = '2d8e4b5a1c0f'
down_revision: Union[str, None] = '1cffa01dcfac'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)

    # 1. Add is_active column to users if not present
    user_cols = [c['name'] for c in insp.get_columns('users')]
    if 'is_active' not in user_cols:
        with op.batch_alter_table('users', schema=None) as batch_op:
            batch_op.add_column(sa.Column('is_active', sa.Boolean(), server_default='1', nullable=False))

    # 2. Add institution review tracking columns if not present
    inst_cols = [c['name'] for c in insp.get_columns('institutions')]
    with op.batch_alter_table('institutions', schema=None) as batch_op:
        if 'reviewer_id' not in inst_cols:
            batch_op.add_column(sa.Column('reviewer_id', sa.Integer(), sa.ForeignKey('users.id', name='fk_institutions_reviewer_id'), nullable=True))
        if 'review_notes' not in inst_cols:
            batch_op.add_column(sa.Column('review_notes', sa.Text(), nullable=True))
        if 'reviewed_at' not in inst_cols:
            batch_op.add_column(sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True))

    # 3. Create institution_decisions table if not exists
    existing_tables = insp.get_table_names()
    if 'institution_decisions' not in existing_tables:
        op.create_table(
            'institution_decisions',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('institution_id', sa.Integer(), sa.ForeignKey('institutions.id'), nullable=False),
            sa.Column('assessment_id', sa.Integer(), sa.ForeignKey('credit_assessments.id'), nullable=False),
            sa.Column('decision', sa.String(), nullable=False),
            sa.Column('notes', sa.Text(), nullable=True),
            sa.Column('decided_by_user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
            sa.Column('decided_at', sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index('ix_institution_decisions_inst', 'institution_decisions', ['institution_id'])
        op.create_index('ix_institution_decisions_assess', 'institution_decisions', ['assessment_id'])

    # 4. Create platform_audit_logs table if not exists
    if 'platform_audit_logs' not in existing_tables:
        op.create_table(
            'platform_audit_logs',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('actor_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
            sa.Column('actor_email', sa.String(), nullable=True),
            sa.Column('action', sa.String(), nullable=False),
            sa.Column('target_type', sa.String(), nullable=False),
            sa.Column('target_id', sa.String(), nullable=True),
            sa.Column('details', sa.JSON(), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index('ix_platform_audit_logs_action', 'platform_audit_logs', ['action'])
        op.create_index('ix_platform_audit_logs_created_at', 'platform_audit_logs', ['created_at'])

    # 5. Create model_training_runs table if not exists
    if 'model_training_runs' not in existing_tables:
        op.create_table(
            'model_training_runs',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('training_run_id', sa.String(), unique=True, nullable=False),
            sa.Column('model_version', sa.String(), nullable=False),
            sa.Column('training_status', sa.String(), nullable=False),
            sa.Column('training_started_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('training_completed_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('training_duration_seconds', sa.Float(), nullable=True),
            sa.Column('dataset_version', sa.String(), nullable=True),
            sa.Column('metrics', sa.JSON(), nullable=True),
            sa.Column('error_summary', sa.Text(), nullable=True),
            sa.Column('triggered_by', sa.String(), nullable=True),
        )
        op.create_index('ix_model_training_runs_run_id', 'model_training_runs', ['training_run_id'])
        op.create_index('ix_model_training_runs_status', 'model_training_runs', ['training_status'])


def downgrade() -> None:
    op.drop_table('model_training_runs')
    op.drop_table('platform_audit_logs')
    op.drop_table('institution_decisions')
    with op.batch_alter_table('institutions', schema=None) as batch_op:
        batch_op.drop_column('reviewed_at')
        batch_op.drop_column('review_notes')
        batch_op.drop_column('reviewer_id')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('is_active')
