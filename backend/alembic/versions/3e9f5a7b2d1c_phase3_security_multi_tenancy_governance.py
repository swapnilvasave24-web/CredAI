"""phase3_security_multi_tenancy_governance

Revision ID: 3e9f5a7b2d1c
Revises: 2d8e4b5a1c0f
Create Date: 2026-11-12 10:45:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = '3e9f5a7b2d1c'
down_revision: Union[str, None] = '2d8e4b5a1c0f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    existing_tables = insp.get_table_names()

    # 1. User security columns
    user_cols = [c['name'] for c in insp.get_columns('users')]
    with op.batch_alter_table('users', schema=None) as batch_op:
        if 'failed_login_attempts' not in user_cols:
            batch_op.add_column(sa.Column('failed_login_attempts', sa.Integer(), server_default='0', nullable=False))
        if 'locked_until' not in user_cols:
            batch_op.add_column(sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True))
        if 'mfa_secret' not in user_cols:
            batch_op.add_column(sa.Column('mfa_secret', sa.String(), nullable=True))
        if 'mfa_enabled' not in user_cols:
            batch_op.add_column(sa.Column('mfa_enabled', sa.Boolean(), server_default='0', nullable=False))
        if 'password_reset_token' not in user_cols:
            batch_op.add_column(sa.Column('password_reset_token', sa.String(), nullable=True))

    # 2. Applicant profile anonymization
    app_cols = [c['name'] for c in insp.get_columns('applicant_profiles')]
    with op.batch_alter_table('applicant_profiles', schema=None) as batch_op:
        if 'is_anonymized' not in app_cols:
            batch_op.add_column(sa.Column('is_anonymized', sa.Boolean(), server_default='0', nullable=False))

    # 3. Financial profile provider verification
    fin_cols = [c['name'] for c in insp.get_columns('financial_profiles')]
    with op.batch_alter_table('financial_profiles', schema=None) as batch_op:
        if 'bureau_source' not in fin_cols:
            batch_op.add_column(sa.Column('bureau_source', sa.String(), server_default='CREDIT_BUREAU_SANDBOX', nullable=True))
        if 'bureau_verification_status' not in fin_cols:
            batch_op.add_column(sa.Column('bureau_verification_status', sa.String(), server_default='VERIFIED', nullable=True))
        if 'alt_data_source' not in fin_cols:
            batch_op.add_column(sa.Column('alt_data_source', sa.String(), server_default='ACCOUNT_AGGREGATOR_SANDBOX', nullable=True))
        if 'alt_data_verification_status' not in fin_cols:
            batch_op.add_column(sa.Column('alt_data_verification_status', sa.String(), server_default='VERIFIED', nullable=True))
        if 'doc_verification_status' not in fin_cols:
            batch_op.add_column(sa.Column('doc_verification_status', sa.String(), server_default='VERIFIED', nullable=True))
        if 'updated_at' not in fin_cols:
            batch_op.add_column(sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True))

    # 4. Credit assessment multi-tenancy & consent
    assess_cols = [c['name'] for c in insp.get_columns('credit_assessments')]
    with op.batch_alter_table('credit_assessments', schema=None) as batch_op:
        if 'institution_id' not in assess_cols:
            batch_op.add_column(sa.Column('institution_id', sa.Integer(), sa.ForeignKey('institutions.id'), nullable=True))
        if 'consent_granted' not in assess_cols:
            batch_op.add_column(sa.Column('consent_granted', sa.Boolean(), server_default='1', nullable=False))
        if 'consent_timestamp' not in assess_cols:
            batch_op.add_column(sa.Column('consent_timestamp', sa.DateTime(timezone=True), nullable=True))
        if 'consent_purpose' not in assess_cols:
            batch_op.add_column(sa.Column('consent_purpose', sa.String(), server_default='CREDIT_EVALUATION', nullable=True))
        if 'application_status' not in assess_cols:
            batch_op.add_column(sa.Column('application_status', sa.String(), server_default='SUBMITTED', nullable=True))

    # 5. Refresh tokens
    if 'refresh_tokens' not in existing_tables:
        op.create_table(
            'refresh_tokens',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('token', sa.String(), unique=True, nullable=False),
            sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
            sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index('ix_refresh_tokens_token', 'refresh_tokens', ['token'])
        op.create_index('ix_refresh_tokens_user_id', 'refresh_tokens', ['user_id'])

    # 6. Revoked tokens (denylist)
    if 'revoked_tokens' not in existing_tables:
        op.create_table(
            'revoked_tokens',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('jti', sa.String(), unique=True, nullable=False),
            sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index('ix_revoked_tokens_jti', 'revoked_tokens', ['jti'])

    # 7. Loan repayment outcomes (feedback loop)
    if 'loan_repayment_outcomes' not in existing_tables:
        op.create_table(
            'loan_repayment_outcomes',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('assessment_id', sa.Integer(), sa.ForeignKey('credit_assessments.id'), unique=True, nullable=False),
            sa.Column('institution_id', sa.Integer(), sa.ForeignKey('institutions.id'), nullable=False),
            sa.Column('repayment_status', sa.String(), nullable=False),
            sa.Column('label_default', sa.Integer(), nullable=False),
            sa.Column('recorded_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('recorded_by_user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
            sa.Column('notes', sa.Text(), nullable=True),
        )
        op.create_index('ix_loan_repayment_outcomes_assessment', 'loan_repayment_outcomes', ['assessment_id'])
        op.create_index('ix_loan_repayment_outcomes_inst', 'loan_repayment_outcomes', ['institution_id'])

    # 8. Adverse action notices (SHAP reasons)
    if 'adverse_action_notices' not in existing_tables:
        op.create_table(
            'adverse_action_notices',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('assessment_id', sa.Integer(), sa.ForeignKey('credit_assessments.id'), unique=True, nullable=False),
            sa.Column('institution_id', sa.Integer(), sa.ForeignKey('institutions.id'), nullable=False),
            sa.Column('credit_score', sa.Integer(), nullable=False),
            sa.Column('principal_reasons', sa.JSON(), nullable=False),
            sa.Column('dispute_contact', sa.String(), server_default='compliance@credai.app', nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index('ix_adverse_action_notices_assessment', 'adverse_action_notices', ['assessment_id'])

    # 9. Data subject requests (DPDP / GDPR)
    if 'data_subject_requests' not in existing_tables:
        op.create_table(
            'data_subject_requests',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
            sa.Column('request_type', sa.String(), nullable=False),
            sa.Column('status', sa.String(), server_default='COMPLETED', nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index('ix_data_subject_requests_user_id', 'data_subject_requests', ['user_id'])


def downgrade() -> None:
    op.drop_table('data_subject_requests')
    op.drop_table('adverse_action_notices')
    op.drop_table('loan_repayment_outcomes')
    op.drop_table('revoked_tokens')
    op.drop_table('refresh_tokens')

