import datetime as dt
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database.db import get_db
from app.models.entities import (
    User, ApplicantProfile, CreditAssessment, RoleEnum,
    AdverseActionNotice, DataSubjectRequest, PlatformAuditLog,
)
from app.schemas.schemas import (
    ApplicantProfileOut, ApplicantProfileUpdate, AssessmentRequest,
    AssessmentResult, AssessmentHistoryItem, ExplanationItem,
    SimulationRequest, SimulationResult,
    AdverseActionNoticeOut, DataSubjectRequestOut,
)
from app.auth.security import require_role
from app.services.inference_service import run_assessment, simulate_assessment

router = APIRouter(tags=["applicant"])


def _get_own_profile(user: User, db: Session) -> ApplicantProfile:
    profile = db.query(ApplicantProfile).filter(ApplicantProfile.user_id == user.id).first()
    if not profile:
        raise HTTPException(status_code=404, detail="Applicant profile not found.")
    return profile


@router.get("/applicant/profile", response_model=ApplicantProfileOut)
def get_profile(user: User = Depends(require_role(RoleEnum.APPLICANT)), db: Session = Depends(get_db)):
    return _get_own_profile(user, db)


@router.put("/applicant/profile", response_model=ApplicantProfileOut)
def update_profile(update: ApplicantProfileUpdate, user: User = Depends(require_role(RoleEnum.APPLICANT)),
                    db: Session = Depends(get_db)):
    profile = _get_own_profile(user, db)
    for field, value in update.model_dump(exclude_unset=True).items():
        setattr(profile, field, value)
    db.commit()
    db.refresh(profile)
    return profile


@router.post("/assessments", response_model=AssessmentResult)
def create_assessment(req: AssessmentRequest, user: User = Depends(require_role(RoleEnum.APPLICANT)),
                       db: Session = Depends(get_db)):
    profile = _get_own_profile(user, db)
    try:
        assessment = run_assessment(db, profile, req)
    except FileNotFoundError:
        raise HTTPException(
            status_code=503,
            detail="Model is not available yet. An administrator must run the training pipeline first.",
        )
    except ValueError as val_err:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid assessment input or calculation error: {val_err}",
        )
    except RuntimeError as run_err:
        raise HTTPException(
            status_code=503,
            detail=f"Inference engine failure: {run_err}",
        )
    contributors = [
        ExplanationItem(
            feature=e.feature, friendly_label=e.friendly_label, shap_value=e.shap_value,
            contribution_type=e.contribution_type, is_synthetic=e.is_synthetic,
        )
        for e in assessment.explanations
    ]
    return AssessmentResult(
        id=assessment.id, model_version=assessment.model_version, credit_score=assessment.credit_score,
        risk_level=assessment.risk_level, default_probability=assessment.default_probability,
        recommendation=assessment.recommendation, created_at=assessment.created_at,
        top_contributors=contributors,
    )


@router.delete("/assessments/{assessment_id}")
def delete_assessment(
    assessment_id: int,
    user: User = Depends(require_role(RoleEnum.APPLICANT)),
    db: Session = Depends(get_db),
):
    profile = _get_own_profile(user, db)
    assessment = (
        db.query(CreditAssessment)
        .filter(CreditAssessment.id == assessment_id, CreditAssessment.applicant_id == profile.id)
        .first()
    )
    if not assessment:
        raise HTTPException(status_code=404, detail="Assessment not found.")
    from app.models.entities import AssessmentExplanation, AdverseActionNotice
    db.query(AssessmentExplanation).filter(AssessmentExplanation.assessment_id == assessment.id).delete()
    db.query(AdverseActionNotice).filter(AdverseActionNotice.assessment_id == assessment.id).delete()
    db.delete(assessment)
    db.commit()
    return {"status": "deleted", "assessment_id": assessment_id}


@router.post("/assessments/simulate", response_model=SimulationResult)
def simulate_score(req: SimulationRequest, user: User = Depends(require_role(RoleEnum.APPLICANT)),
                   db: Session = Depends(get_db)):
    profile = _get_own_profile(user, db)
    try:
        return simulate_assessment(profile, req.model_dump(exclude_unset=True))
    except FileNotFoundError:
        raise HTTPException(
            status_code=503,
            detail="Model is not available yet. An administrator must run the training pipeline first.",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Simulation error: {exc}",
        )


@router.get("/assessments", response_model=list[AssessmentHistoryItem])
def list_assessments(user: User = Depends(require_role(RoleEnum.APPLICANT)), db: Session = Depends(get_db)):
    profile = _get_own_profile(user, db)
    assessments = (
        db.query(CreditAssessment)
        .filter(CreditAssessment.applicant_id == profile.id)
        .order_by(CreditAssessment.created_at.desc(), CreditAssessment.id.desc())
        .all()
    )
    return assessments



@router.get("/assessments/{assessment_id}", response_model=AssessmentResult)
def get_assessment(assessment_id: int, user: User = Depends(require_role(RoleEnum.APPLICANT)),
                    db: Session = Depends(get_db)):
    profile = _get_own_profile(user, db)
    assessment = (
        db.query(CreditAssessment)
        .filter(CreditAssessment.id == assessment_id, CreditAssessment.applicant_id == profile.id)
        .first()
    )
    if not assessment:
        raise HTTPException(status_code=404, detail="Assessment not found.")
    contributors = [
        ExplanationItem(
            feature=e.feature, friendly_label=e.friendly_label, shap_value=e.shap_value,
            contribution_type=e.contribution_type, is_synthetic=e.is_synthetic,
        )
        for e in assessment.explanations
    ]
    return AssessmentResult(
        id=assessment.id, model_version=assessment.model_version, credit_score=assessment.credit_score,
        risk_level=assessment.risk_level, default_probability=assessment.default_probability,
        recommendation=assessment.recommendation, created_at=assessment.created_at,
        top_contributors=contributors,
    )


@router.delete("/assessments/{assessment_id}")
def delete_assessment(
    assessment_id: int,
    user: User = Depends(require_role(RoleEnum.APPLICANT)),
    db: Session = Depends(get_db),
):
    profile = _get_own_profile(user, db)
    assessment = (
        db.query(CreditAssessment)
        .filter(CreditAssessment.id == assessment_id, CreditAssessment.applicant_id == profile.id)
        .first()
    )
    if not assessment:
        raise HTTPException(status_code=404, detail="Assessment not found.")
    from app.models.entities import AssessmentExplanation, AdverseActionNotice
    db.query(AssessmentExplanation).filter(AssessmentExplanation.assessment_id == assessment.id).delete()
    db.query(AdverseActionNotice).filter(AdverseActionNotice.assessment_id == assessment.id).delete()
    db.delete(assessment)
    db.commit()
    return {"status": "deleted", "assessment_id": assessment_id}


@router.get("/assessments/{assessment_id}/explanation", response_model=list[ExplanationItem])
def get_explanation(assessment_id: int, user: User = Depends(require_role(RoleEnum.APPLICANT)),
                     db: Session = Depends(get_db)):
    profile = _get_own_profile(user, db)
    assessment = (
        db.query(CreditAssessment)
        .filter(CreditAssessment.id == assessment_id, CreditAssessment.applicant_id == profile.id)
        .first()
    )
    if not assessment:
        raise HTTPException(status_code=404, detail="Assessment not found.")
    return [
        ExplanationItem(
            feature=e.feature, friendly_label=e.friendly_label, shap_value=e.shap_value,
            contribution_type=e.contribution_type, is_synthetic=e.is_synthetic,
        )
        for e in assessment.explanations
    ]


@router.get("/assessments/{assessment_id}/adverse-action", response_model=AdverseActionNoticeOut)
def get_adverse_action_notice(
    assessment_id: int,
    user: User = Depends(require_role(RoleEnum.APPLICANT)),
    db: Session = Depends(get_db),
):
    """
    Returns FCRA/Equal Credit Opportunity Act compliant Adverse Action Notice with
    top negative SHAP reasons explaining risk factors and score.
    """
    profile = _get_own_profile(user, db)
    assessment = (
        db.query(CreditAssessment)
        .filter(CreditAssessment.id == assessment_id, CreditAssessment.applicant_id == profile.id)
        .first()
    )
    if not assessment:
        raise HTTPException(status_code=404, detail="Assessment not found.")

    notice = (
        db.query(AdverseActionNotice)
        .filter(AdverseActionNotice.assessment_id == assessment_id)
        .first()
    )
    now_utc = dt.datetime.now(dt.timezone.utc)
    if not notice:
        # Generate notice dynamically from stored SHAP explanations
        neg_factors = [
            {"factor": e.friendly_label, "impact": round(e.shap_value, 4)}
            for e in sorted(assessment.explanations, key=lambda x: x.shap_value, reverse=True)
            if e.contribution_type == "increases_risk"
        ][:4]
        if not neg_factors:
            neg_factors = [{"factor": "Credit score below underwriting threshold", "impact": 0.05}]

        notice = AdverseActionNotice(
            assessment_id=assessment.id,
            institution_id=assessment.institution_id or 1,
            credit_score=assessment.credit_score,
            principal_reasons=neg_factors,
            dispute_contact="compliance@credai.app",
            created_at=now_utc,
        )
        db.add(notice)
        db.commit()
        db.refresh(notice)

    created_str = notice.created_at.isoformat() if notice.created_at else now_utc.isoformat()
    return AdverseActionNoticeOut(
        id=notice.id,
        assessment_id=notice.assessment_id,
        credit_score=notice.credit_score,
        principal_reasons=notice.principal_reasons,
        dispute_contact=notice.dispute_contact,
        created_at=created_str,
    )


@router.post("/applicant/data-deletion-request", response_model=DataSubjectRequestOut)
def request_data_deletion(
    user: User = Depends(require_role(RoleEnum.APPLICANT)),
    db: Session = Depends(get_db),
):
    """
    DPDP Act / GDPR Article 17 Right to Erasure:
    Anonymizes applicant PII while retaining audit-compliant immutable records.
    """
    profile = _get_own_profile(user, db)
    now_utc = dt.datetime.now(dt.timezone.utc)

    # 1. Anonymize user record
    user.name = "Anonymized Applicant"
    user.email = f"erased_{user.id}_{int(now_utc.timestamp())}@credai.internal"
    user.is_active = False

    # 2. Mark profile as anonymized and purge sensitive attributes
    profile.is_anonymized = True
    profile.employment_type = "REDACTED"
    profile.education_level = "REDACTED"
    profile.family_status = "REDACTED"
    profile.housing_type = "REDACTED"

    # 3. Create compliance tracking record
    dsr = DataSubjectRequest(
        user_id=user.id,
        request_type="ERASURE",
        status="COMPLETED",
        created_at=now_utc,
        completed_at=now_utc,
    )
    db.add(dsr)

    # 4. Append-only audit record
    db.add(PlatformAuditLog(
        actor_id=user.id,
        actor_email=user.email,
        action="DATA_SUBJECT_ERASURE_COMPLETED",
        target_type="APPLICANT_PROFILE",
        target_id=str(profile.id),
        details={"status": "ANONYMIZED_AND_DEACTIVATED"},
        created_at=now_utc,
    ))
    db.commit()
    db.refresh(dsr)

    return DataSubjectRequestOut(
        id=dsr.id,
        request_type=dsr.request_type,
        status=dsr.status,
        created_at=dsr.created_at.isoformat(),
        message="Personal identifying data has been successfully erased under DPDP Act / GDPR compliance.",
    )


@router.get("/applicant/data-export")
def export_applicant_data(
    user: User = Depends(require_role(RoleEnum.APPLICANT)),
    db: Session = Depends(get_db),
):
    """
    DPDP Act / GDPR Article 20 Right to Data Portability:
    Provides complete export of all applicant records, assessments, and consent history.
    """
    profile = _get_own_profile(user, db)
    now_utc = dt.datetime.now(dt.timezone.utc)

    assessments_data = []
    for a in profile.assessments:
        assessments_data.append({
            "assessment_id": a.id,
            "institution_id": a.institution_id,
            "credit_score": a.credit_score,
            "risk_level": a.risk_level,
            "default_probability": a.default_probability,
            "recommendation": a.recommendation,
            "consent_granted": a.consent_granted,
            "consent_timestamp": a.consent_timestamp.isoformat() if a.consent_timestamp else None,
            "application_status": a.application_status,
            "created_at": a.created_at.isoformat() if a.created_at else None,
            "explanations": [
                {
                    "feature": e.feature,
                    "label": e.friendly_label,
                    "shap_value": e.shap_value,
                    "type": e.contribution_type,
                }
                for e in a.explanations
            ],
        })

    dsr = DataSubjectRequest(
        user_id=user.id,
        request_type="EXPORT",
        status="COMPLETED",
        created_at=now_utc,
        completed_at=now_utc,
    )
    db.add(dsr)
    db.add(PlatformAuditLog(
        actor_id=user.id,
        actor_email=user.email,
        action="DATA_SUBJECT_EXPORT_COMPLETED",
        target_type="APPLICANT_PROFILE",
        target_id=str(profile.id),
        details={"assessments_exported": len(assessments_data)},
        created_at=now_utc,
    ))
    db.commit()

    return {
        "user": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "created_at": user.created_at.isoformat() if user.created_at else None,
        },
        "profile": {
            "id": profile.id,
            "age": profile.age,
            "employment_type": profile.employment_type,
            "education_level": profile.education_level,
            "family_status": profile.family_status,
            "housing_type": profile.housing_type,
            "employment_years": profile.employment_years,
            "is_anonymized": profile.is_anonymized,
        },
        "assessments": assessments_data,
        "exported_at": now_utc.isoformat(),
    }


@router.post("/consent/revoke")
def revoke_consent(
    user: User = Depends(require_role(RoleEnum.APPLICANT)),
    db: Session = Depends(get_db),
):
    """Explicitly revokes data-processing consent on the applicant's assessments and logs an audit event."""
    from app.models.entities import PlatformAuditLog

    profile = db.query(ApplicantProfile).filter(ApplicantProfile.user_id == user.id).first()
    updated = 0
    if profile:
        assessments = db.query(CreditAssessment).filter(CreditAssessment.applicant_id == profile.id).all()
        for a in assessments:
            if a.consent_granted:
                a.consent_granted = False
                updated += 1

    db.add(PlatformAuditLog(
        actor_id=user.id,
        actor_email=user.email,
        action="CONSENT_REVOKED",
        target_type="applicant_consent",
        target_id=str(user.id),
        details={"assessments_updated": updated},
    ))
    db.commit()
    return {"status": "revoked", "assessments_updated": updated}
