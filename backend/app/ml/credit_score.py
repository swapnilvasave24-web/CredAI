"""
Converts a model default-probability into the CredAI Credit Score, risk
category, and loan recommendation.

Authoritative credit score range: 300 to 850.
Mapping logic:
  - Input: Calibrated default probability p in [0.0, 1.0].
  - Output: Integer credit score S in [300, 850].
  - Formula: S = round(SCORE_MAX - p * (SCORE_MAX - SCORE_MIN))
  - Monotonicity: dS/dp = -(SCORE_MAX - SCORE_MIN) < 0.
    Higher predicted default risk strictly decreases (or maintains) the credit score.
    p = 0.00 -> Score = 850
    p = 1.00 -> Score = 300
  - Invalid values (NaN, Inf, None, out-of-bounds) are rejected safely.
"""
import math
from dataclasses import dataclass

SCORE_MIN = 300
SCORE_MAX = 850

# Risk bands (relative to default probability)
# LOW_RISK:    prob_default <= 0.10  (Scores 795 - 850)
# MEDIUM_RISK: 0.10 < prob <= 0.35   (Scores 658 - 794)
# HIGH_RISK:   prob_default > 0.35   (Scores 300 - 657)
_LOW_RISK_MAX_PROB    = 0.10
_MEDIUM_RISK_MAX_PROB = 0.35


@dataclass
class CreditResult:
    default_probability: float
    credit_score: int
    risk_level: str
    recommendation: str


def validate_probability(prob_default: float) -> float:
    """
    Validates that the predicted default probability is a valid finite float in [0.0, 1.0].
    Tolerates negligible floating-point inaccuracies within [-1e-5, 1.00001].
    Raises ValueError on non-finite, missing, or out-of-bounds inputs.
    """
    if prob_default is None:
        raise ValueError("Default probability cannot be None.")
    try:
        val = float(prob_default)
    except (TypeError, ValueError) as err:
        raise ValueError(f"Default probability must be a float, got: {prob_default}") from err

    if not math.isfinite(val):
        raise ValueError(f"Default probability must be a finite number, got: {val}")

    if val < -1e-5 or val > (1.0 + 1e-5):
        raise ValueError(f"Default probability {val} is out of valid bounds [0.0, 1.0]")

    return min(max(val, 0.0), 1.0)


def probability_to_score(prob_default: float) -> int:
    """
    Monotonically maps default probability p in [0.0, 1.0] to credit score in [300, 850].
    Strictly non-increasing: as risk increases, score decreases.
    """
    p = validate_probability(prob_default)
    score = int(round(SCORE_MAX - p * (SCORE_MAX - SCORE_MIN)))
    return max(SCORE_MIN, min(SCORE_MAX, score))


def risk_level(prob_default: float) -> str:
    p = validate_probability(prob_default)
    if p <= _LOW_RISK_MAX_PROB:
        return "LOW_RISK"
    if p <= _MEDIUM_RISK_MAX_PROB:
        return "MEDIUM_RISK"
    return "HIGH_RISK"


def compute_proposed_emi(
    principal: float,
    annual_interest_rate: float | None = None,
    tenure_months: int | None = None,
) -> float:
    """Standard reducing-balance EMI formula; handles 0% or missing rate safely."""
    from app.config import settings

    if principal <= 0:
        return 0.0
    n = max(1, int(tenure_months or settings.DEFAULT_LOAN_TENURE_MONTHS))
    rate = settings.DEFAULT_ANNUAL_INTEREST_RATE if annual_interest_rate is None else max(0.0, float(annual_interest_rate))
    r = rate / 12.0
    if r == 0.0:
        return principal / n
    factor = (1.0 + r) ** n
    return principal * r * factor / (factor - 1.0)


def evaluate_affordability(
    monthly_income: float,
    monthly_annuity: float,
    requested_credit_amount: float,
    annual_interest_rate: float | None = None,
    assumed_tenure_months: int | None = None,
) -> dict:
    """
    Computes proposed EMI, total EMI, EMI-to-income, DTI, Loan-to-Income, and
    disposable monthly income against configurable lending thresholds.
    Critical affordability failures cannot be overridden by ML score.
    """
    from app.config import settings

    if monthly_income <= 0 or not math.isfinite(monthly_income):
        return {
            "proposed_emi": 0.0,
            "existing_emi": round(max(0.0, monthly_annuity), 2),
            "total_emi": round(max(0.0, monthly_annuity), 2),
            "disposable_monthly_income": 0.0,
            "emi_to_income_ratio": 1.0,
            "dti_ratio": 1.0,
            "loan_to_income_ratio": 999.0,
            "passed": False,
            "failures": ["Monthly income must be positive."],
        }

    existing_emi = max(0.0, float(monthly_annuity))
    proposed_emi = compute_proposed_emi(
        requested_credit_amount,
        annual_interest_rate=annual_interest_rate,
        tenure_months=assumed_tenure_months,
    )
    total_emi = existing_emi + proposed_emi
    emi_to_income = existing_emi / monthly_income
    dti = total_emi / monthly_income
    lti = requested_credit_amount / monthly_income
    disposable = monthly_income - total_emi

    failures = []
    if emi_to_income > settings.MAX_EMI_TO_INCOME_RATIO:
        failures.append(
            f"Existing EMI-to-income ratio {emi_to_income:.2f} exceeds max {settings.MAX_EMI_TO_INCOME_RATIO:.2f}"
        )
    if dti > settings.MAX_DTI_RATIO:
        failures.append(f"Total DTI ratio {dti:.2f} exceeds max {settings.MAX_DTI_RATIO:.2f}")
    if lti > settings.MAX_LOAN_TO_INCOME_RATIO:
        failures.append(
            f"Loan-to-income ratio {lti:.1f}x exceeds max {settings.MAX_LOAN_TO_INCOME_RATIO:.1f}x"
        )
    if disposable <= 0:
        failures.append("Disposable monthly income after proposed EMI is non-positive.")

    return {
        "proposed_emi": round(proposed_emi, 2),
        "existing_emi": round(existing_emi, 2),
        "total_emi": round(total_emi, 2),
        "disposable_monthly_income": round(disposable, 2),
        "emi_to_income_ratio": round(emi_to_income, 4),
        "dti_ratio": round(dti, 4),
        "loan_to_income_ratio": round(lti, 2),
        "passed": len(failures) == 0,
        "failures": failures,
    }


def loan_recommendation(
    prob_default: float,
    threshold: float = 0.30,
    affordability_passed: bool = True,
) -> str:
    """
    Uses the PR-optimal threshold from training to set the ELIGIBLE cut-off.
    Hard affordability failures always result in NOT_ELIGIBLE regardless of ML score.
    """
    if not affordability_passed:
        return "NOT_ELIGIBLE"
    p = validate_probability(prob_default)
    review_cutoff = min(threshold * 1.5, 0.60)
    if p <= threshold:
        return "ELIGIBLE"
    if p <= review_cutoff:
        return "REVIEW_REQUIRED"
    return "NOT_ELIGIBLE"


def build_credit_result(
    prob_default: float,
    threshold: float = 0.30,
    monthly_income: float | None = None,
    monthly_annuity: float | None = None,
    requested_credit_amount: float | None = None,
    annual_interest_rate: float | None = None,
    assumed_tenure_months: int | None = None,
) -> CreditResult:
    p = validate_probability(prob_default)
    affordability_passed = True
    if monthly_income is not None and monthly_annuity is not None and requested_credit_amount is not None:
        aff = evaluate_affordability(
            monthly_income,
            monthly_annuity,
            requested_credit_amount,
            annual_interest_rate=annual_interest_rate,
            assumed_tenure_months=assumed_tenure_months,
        )
        affordability_passed = aff["passed"]
    return CreditResult(
        default_probability=round(float(p), 4),
        credit_score=probability_to_score(p),
        risk_level=risk_level(p),
        recommendation=loan_recommendation(p, threshold, affordability_passed=affordability_passed),
    )

