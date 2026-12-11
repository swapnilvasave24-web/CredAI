import enum
import datetime as dt

from sqlalchemy import (
    Column, Integer, String, Float, ForeignKey, DateTime, Enum, Text, JSON, Boolean,
    CheckConstraint, UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database.db import Base


def _now_utc():
    return dt.datetime.now(dt.timezone.utc)


class RoleEnum(str, enum.Enum):
    APPLICANT = "APPLICANT"
    INSTITUTION = "INSTITUTION"
    ADMIN = "ADMIN"


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(Enum(RoleEnum), nullable=False)
    institution_id = Column(Integer, ForeignKey("institutions.id"), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now_utc)

    # Enterprise security & account lockout fields
    failed_login_attempts = Column(Integer, default=0, nullable=False)
    locked_until = Column(DateTime(timezone=True), nullable=True)
    email_verified = Column(Boolean, default=True, nullable=False)
    email_verification_token = Column(String, nullable=True)
    password_reset_token = Column(String, nullable=True)
    password_reset_expires_at = Column(DateTime(timezone=True), nullable=True)
    mfa_secret = Column(String, nullable=True)
    mfa_enabled = Column(Boolean, default=False, nullable=False)

    applicant_profile = relationship("ApplicantProfile", back_populates="user", uselist=False)
    institution = relationship("Institution", foreign_keys=[institution_id], back_populates="users")
    refresh_tokens = relationship("RefreshToken", back_populates="user", cascade="all, delete-orphan")


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    id = Column(Integer, primary_key=True)
    token = Column(String, unique=True, index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    is_revoked = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False)

    user = relationship("User", back_populates="refresh_tokens")


class RevokedToken(Base):
    """Denylist for fast stateless JWT invalidation."""
    __tablename__ = "revoked_tokens"
    id = Column(Integer, primary_key=True)
    jti = Column(String, unique=True, index=True, nullable=False)
    revoked_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)


class ApplicantProfile(Base):
    __tablename__ = "applicant_profiles"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    age = Column(Integer)
    employment_type = Column(String)
    education_level = Column(String)
    family_status = Column(String)
    housing_type = Column(String)
    employment_years = Column(Float)
    is_anonymized = Column(Boolean, default=False, nullable=False)

    user = relationship("User", back_populates="applicant_profile")
    financial_profile = relationship("FinancialProfile", back_populates="applicant", uselist=False)
    assessments = relationship("CreditAssessment", back_populates="applicant")


class FinancialProfile(Base):
    __tablename__ = "financial_profiles"
    id = Column(Integer, primary_key=True)
    applicant_id = Column(Integer, ForeignKey("applicant_profiles.id"), unique=True, nullable=False)
    monthly_income = Column(Float)
    requested_credit_amount = Column(Float)
    monthly_annuity = Column(Float)
    existing_debt_ratio = Column(Float)
    bureau_loan_count = Column(Integer)
    bureau_overdue_ratio = Column(Float)
    prev_application_count = Column(Integer)
    prev_approval_rate = Column(Float)
    installment_late_ratio = Column(Float)
    installment_avg_days_late = Column(Float)
    ext_source_1 = Column(Float)
    ext_source_2 = Column(Float)
    ext_source_3 = Column(Float)

    # Synthetic alternative-data layer
    syn_upi_txn_count_monthly = Column(Float)
    syn_avg_txn_amount = Column(Float)
    syn_txn_consistency = Column(Float)
    syn_utility_payment_reliability = Column(Float)
    syn_monthly_savings_rate = Column(Float)
    syn_income_stability_score = Column(Float)

    # Provider sandbox source attribution & verification metadata
    bureau_source = Column(String, default="CREDIT_BUREAU_SANDBOX")
    bureau_verification_status = Column(String, default="SELF_DECLARED")
    alt_data_source = Column(String, default="ACCOUNT_AGGREGATOR_SANDBOX")
    alt_data_verification_status = Column(String, default="SELF_DECLARED")
    doc_verification_status = Column(String, default="SELF_DECLARED")
    updated_at = Column(DateTime(timezone=True), default=_now_utc, onupdate=_now_utc)

    applicant = relationship("ApplicantProfile", back_populates="financial_profile")


class CreditAssessment(Base):
    __tablename__ = "credit_assessments"
    id = Column(Integer, primary_key=True)
    applicant_id = Column(Integer, ForeignKey("applicant_profiles.id"), nullable=False, index=True)
    institution_id = Column(Integer, ForeignKey("institutions.id"), nullable=True, index=True)
    model_version = Column(String, nullable=False)
    credit_score = Column(Integer, nullable=False)
    risk_level = Column(String, nullable=False)
    default_probability = Column(Float, nullable=False)
    recommendation = Column(String, nullable=False)

    # Multi-tenancy, explicit consent & status
    consent_granted = Column(Boolean, default=False, nullable=False)
    consent_timestamp = Column(DateTime(timezone=True), default=_now_utc, nullable=False)
    consent_purpose = Column(String, default="CREDIT_EVALUATION")
    application_status = Column(String, default="SUBMITTED", index=True)  # SUBMITTED, UNDER_REVIEW, APPROVED, REJECTED, MORE_INFO

    created_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False)

    __table_args__ = (
        CheckConstraint("credit_score >= 300 AND credit_score <= 850", name="ck_credit_score_range"),
        CheckConstraint("default_probability >= 0.0 AND default_probability <= 1.0", name="ck_default_probability_range"),
    )

    applicant = relationship("ApplicantProfile", back_populates="assessments")
    institution = relationship("Institution")
    explanations = relationship("AssessmentExplanation", back_populates="assessment", cascade="all, delete-orphan")
    audit_logs = relationship("AssessmentAuditLog", back_populates="assessment", cascade="all, delete-orphan")
    repayment_outcome = relationship("LoanRepaymentOutcome", back_populates="assessment", uselist=False)
    adverse_action_notice = relationship("AdverseActionNotice", back_populates="assessment", uselist=False)


class LoanRepaymentOutcome(Base):
    """Real repayment label feedback loop for continuous model retraining."""
    __tablename__ = "loan_repayment_outcomes"
    id = Column(Integer, primary_key=True)
    assessment_id = Column(Integer, ForeignKey("credit_assessments.id"), unique=True, nullable=False, index=True)
    institution_id = Column(Integer, ForeignKey("institutions.id"), nullable=False, index=True)
    repayment_status = Column(String, nullable=False)  # CURRENT, DELINQUENT_30, DELINQUENT_90, DEFAULTED, PAID_OFF
    label_default = Column(Integer, nullable=False)    # 1 if default/90+ delinquent, 0 if current/paid
    recorded_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False)
    recorded_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    notes = Column(Text, nullable=True)

    assessment = relationship("CreditAssessment", back_populates="repayment_outcome")


class AdverseActionNotice(Base):
    """Adverse action reasons generated from SHAP explainability for declined loans."""
    __tablename__ = "adverse_action_notices"
    id = Column(Integer, primary_key=True)
    assessment_id = Column(Integer, ForeignKey("credit_assessments.id"), unique=True, nullable=False, index=True)
    institution_id = Column(Integer, ForeignKey("institutions.id"), nullable=False, index=True)
    credit_score = Column(Integer, nullable=False)
    principal_reasons = Column(JSON, nullable=False)  # Top adverse SHAP factors in plain English
    dispute_contact = Column(String, default="compliance@credai.app")
    created_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False)

    assessment = relationship("CreditAssessment", back_populates="adverse_action_notice")


class DataSubjectRequest(Base):
    """DPDP Act / GDPR data export and erasure management."""
    __tablename__ = "data_subject_requests"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    request_type = Column(String, nullable=False)  # EXPORT, ERASURE
    status = Column(String, default="COMPLETED", nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)


class AssessmentAuditLog(Base):
    __tablename__ = "assessment_audit_logs"
    id = Column(Integer, primary_key=True)
    assessment_id = Column(Integer, ForeignKey("credit_assessments.id"), nullable=False)
    original_score = Column(Integer, nullable=False)
    corrected_score = Column(Integer, nullable=False)
    reason = Column(String, nullable=False)
    corrected_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False)

    assessment = relationship("CreditAssessment", back_populates="audit_logs")


class AssessmentExplanation(Base):
    __tablename__ = "assessment_explanations"
    id = Column(Integer, primary_key=True)
    assessment_id = Column(Integer, ForeignKey("credit_assessments.id"), nullable=False)
    feature = Column(String, nullable=False)
    friendly_label = Column(String, nullable=False)
    shap_value = Column(Float, nullable=False)
    contribution_type = Column(String, nullable=False)
    is_synthetic = Column(Boolean, default=False)

    assessment = relationship("CreditAssessment", back_populates="explanations")


class Institution(Base):
    __tablename__ = "institutions"
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    type = Column(String, nullable=False)  # Bank / NBFC / FinTech
    status = Column(String, default="ACTIVE")
    reviewer_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    review_notes = Column(Text, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)

    users = relationship("User", foreign_keys=[User.institution_id], back_populates="institution")
    reviewer = relationship("User", foreign_keys=[reviewer_id])
    decisions = relationship("InstitutionDecision", back_populates="institution")


class FederatedRound(Base):
    __tablename__ = "federated_rounds"
    id = Column(Integer, primary_key=True)
    run_id = Column(String, nullable=False, default="default_run", index=True)
    round_number = Column(Integer, nullable=False)
    status = Column(String, nullable=False)
    global_model_version = Column(String, nullable=False)
    participating_clients = Column(JSON)
    metrics = Column(JSON)
    created_at = Column(DateTime, default=dt.datetime.utcnow)


class ModelVersion(Base):
    __tablename__ = "model_versions"
    id = Column(Integer, primary_key=True)
    version = Column(String, nullable=False, unique=True, index=True)
    algorithm = Column(String, nullable=False)
    status = Column(String, nullable=False, default="CHALLENGER", index=True)
    preprocessor_hash = Column(String, nullable=True)
    holdout_hash = Column(String, nullable=True)
    model_path = Column(String, nullable=True)
    metrics = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=dt.datetime.utcnow)
    promoted_at = Column(DateTime, nullable=True)


class InstitutionDecision(Base):
    __tablename__ = "institution_decisions"
    id = Column(Integer, primary_key=True)
    institution_id = Column(Integer, ForeignKey("institutions.id"), nullable=False, index=True)
    assessment_id = Column(Integer, ForeignKey("credit_assessments.id"), nullable=False, index=True)
    decision = Column(String, nullable=False)  # APPROVED, REJECTED, MORE_INFO
    notes = Column(Text, nullable=True)
    decided_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    decided_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False)

    institution = relationship("Institution", back_populates="decisions")
    assessment = relationship("CreditAssessment")
    reviewer = relationship("User", foreign_keys=[decided_by_user_id])


class PlatformAuditLog(Base):
    __tablename__ = "platform_audit_logs"
    id = Column(Integer, primary_key=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    actor_email = Column(String, nullable=True)
    action = Column(String, nullable=False, index=True)
    target_type = Column(String, nullable=False, index=True)
    target_id = Column(String, nullable=True)
    details = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False, index=True)


class ModelTrainingRun(Base):
    __tablename__ = "model_training_runs"
    id = Column(Integer, primary_key=True)
    training_run_id = Column(String, unique=True, index=True, nullable=False)
    model_version = Column(String, nullable=False)
    training_status = Column(String, nullable=False, index=True)  # started, running, succeeded, failed
    training_started_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False)
    training_completed_at = Column(DateTime(timezone=True), nullable=True)
    training_duration_seconds = Column(Float, nullable=True)
    dataset_version = Column(String, nullable=True)
    metrics = Column(JSON, nullable=True)
    error_summary = Column(Text, nullable=True)
    triggered_by = Column(String, nullable=True)


class InstitutionDataset(Base):
    __tablename__ = "institution_datasets"
    id = Column(Integer, primary_key=True)
    institution_id = Column(Integer, ForeignKey("institutions.id"), nullable=False, index=True)
    filename = Column(String, nullable=False)
    file_path = Column(String, nullable=False)
    row_count = Column(Integer, default=0, nullable=False)
    feature_columns = Column(JSON, nullable=True)
    validation_status = Column(String, default="VALID", nullable=False)  # VALID | INVALID
    validation_errors = Column(JSON, nullable=True)
    uploaded_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False)


class InstitutionLocalModel(Base):
    __tablename__ = "institution_local_models"
    id = Column(Integer, primary_key=True)
    institution_id = Column(Integer, ForeignKey("institutions.id"), nullable=False, index=True)
    dataset_id = Column(Integer, ForeignKey("institution_datasets.id"), nullable=True)
    version = Column(String, nullable=False, index=True)
    algorithm = Column(String, nullable=False)  # logistic_regression | xgboost
    status = Column(String, default="COMPLETED", nullable=False)  # TRAINING | COMPLETED | FAILED
    artifact_path = Column(String, nullable=True)
    preprocessor_path = Column(String, nullable=True)
    metrics = Column(JSON, nullable=True)
    hyperparameters = Column(JSON, nullable=True)
    sample_count = Column(Integer, default=0, nullable=False)
    weight_dim = Column(Integer, nullable=True)
    is_active = Column(Boolean, default=False, nullable=False)
    eligible_for_federation = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False)


class FederatedOrchestrationRound(Base):
    __tablename__ = "federated_orchestration_rounds"
    id = Column(Integer, primary_key=True)
    round_number = Column(Integer, nullable=False)
    status = Column(String, default="CREATED", nullable=False)  # CREATED | AGGREGATED | APPROVED | REJECTED | DEPLOYED
    aggregation_strategy = Column(String, default="fedavg", nullable=False)
    min_participants = Column(Integer, default=2, nullable=False)
    local_epochs = Column(Integer, default=1, nullable=False)
    selected_institution_ids = Column(JSON, nullable=True)
    global_model_version = Column(String, nullable=True)
    global_artifact_path = Column(String, nullable=True)
    global_metrics = Column(JSON, nullable=True)
    dp_epsilon = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)


class FederatedRoundParticipant(Base):
    __tablename__ = "federated_round_participants"
    id = Column(Integer, primary_key=True)
    round_id = Column(Integer, ForeignKey("federated_orchestration_rounds.id"), nullable=False, index=True)
    institution_id = Column(Integer, ForeignKey("institutions.id"), nullable=False, index=True)
    local_model_id = Column(Integer, ForeignKey("institution_local_models.id"), nullable=True)
    status = Column(String, default="SELECTED", nullable=False)  # SELECTED | AGGREGATED | REJECTED
    sample_count = Column(Integer, default=0, nullable=False)
    weight_dim = Column(Integer, nullable=True)
    rejection_reason = Column(Text, nullable=True)
    submitted_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False)


class GlobalModelDeployment(Base):
    __tablename__ = "global_model_deployments"
    id = Column(Integer, primary_key=True)
    global_model_version = Column(String, nullable=False, index=True)
    round_id = Column(Integer, ForeignKey("federated_orchestration_rounds.id"), nullable=False)
    institution_id = Column(Integer, ForeignKey("institutions.id"), nullable=False, index=True)
    deployed_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    status = Column(String, default="DEPLOYED", nullable=False)  # DEPLOYED | ROLLED_BACK
    deployed_at = Column(DateTime(timezone=True), default=_now_utc, nullable=False)
