"""fix_credit_score_bounds_and_audit

Revision ID: 1cffa01dcfac
Revises: 
Create Date: 2026-10-17 10:53:24.842375

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
import datetime as dt
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1cffa01dcfac'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_tables = insp.get_table_names()

    # If running against a fresh database, initialize schema
    if 'credit_assessments' not in existing_tables:
        from app.database.db import Base
        Base.metadata.create_all(bind)
        return

    # 1. Create assessment_audit_logs table if not exists
    if 'assessment_audit_logs' not in existing_tables:
        op.create_table(
            'assessment_audit_logs',
            sa.Column('id', sa.Integer(), nullable=False, primary_key=True),
            sa.Column('assessment_id', sa.Integer(), sa.ForeignKey('credit_assessments.id'), nullable=False),
            sa.Column('original_score', sa.Integer(), nullable=False),
            sa.Column('corrected_score', sa.Integer(), nullable=False),
            sa.Column('reason', sa.String(), nullable=False),
            sa.Column('corrected_at', sa.DateTime(timezone=True), nullable=False),
        )

    # 2. Inspect existing records in credit_assessments and correct out-of-bounds scores
    # Select existing assessments
    assessments_table = sa.Table(
        'credit_assessments',
        sa.MetaData(),
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('credit_score', sa.Integer),
        sa.Column('default_probability', sa.Float),
        sa.Column('model_version', sa.String),
    )
    audit_table = sa.Table(
        'assessment_audit_logs',
        sa.MetaData(),
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('assessment_id', sa.Integer),
        sa.Column('original_score', sa.Integer),
        sa.Column('corrected_score', sa.Integer),
        sa.Column('reason', sa.String),
        sa.Column('corrected_at', sa.DateTime(timezone=True)),
    )

    conn = op.get_bind()
    rows = conn.execute(sa.select(assessments_table.c.id, assessments_table.c.credit_score, assessments_table.c.default_probability)).fetchall()

    now_utc = dt.datetime.now(dt.timezone.utc)
    for row in rows:
        aid, score, prob = row[0], row[1], row[2]
        if score > 850 or score < 300:
            # Recompute score using authoritative 300-850 monotonic mapping:
            # score = round(850 - prob * (850 - 300))
            prob_clean = min(max(float(prob or 0.0), 0.0), 1.0)
            corrected = int(round(850.0 - prob_clean * 550.0))
            corrected = max(300, min(850, corrected))

            # Insert audit record
            conn.execute(
                audit_table.insert().values(
                    assessment_id=aid,
                    original_score=score,
                    corrected_score=corrected,
                    reason=f"Legacy score {score} recalculated using authoritative 300-850 range based on original default probability {prob_clean:.4f}",
                    corrected_at=now_utc,
                )
            )

            # Update score in credit_assessments
            conn.execute(
                assessments_table.update()
                .where(assessments_table.c.id == aid)
                .values(credit_score=corrected)
            )

    # 3. Add table constraints in batch mode
    with op.batch_alter_table('credit_assessments', schema=None) as batch_op:
        batch_op.create_check_constraint(
            'ck_credit_score_range',
            'credit_score >= 300 AND credit_score <= 850'
        )
        batch_op.create_check_constraint(
            'ck_default_probability_range',
            'default_probability >= 0.0 AND default_probability <= 1.0'
        )


def downgrade() -> None:
    with op.batch_alter_table('credit_assessments', schema=None) as batch_op:
        batch_op.drop_constraint('ck_credit_score_range', type_='check')
        batch_op.drop_constraint('ck_default_probability_range', type_='check')

    op.drop_table('assessment_audit_logs')

