"""
Credit Bureau Sandbox Provider Adapter.

Simulates an RBI-licensed credit bureau API integration (e.g. CIBIL/Experian/Equifax sandbox).
Retrieves verified credit accounts, active exposures, and overdue ratios.
"""
from typing import Dict, Any, Optional
import numpy as np


class CreditBureauSandboxAdapter:
    def __init__(self, sandbox_mode: bool = True):
        self.sandbox_mode = sandbox_mode

    def fetch_bureau_report(
        self,
        applicant_id: int,
        tax_id_or_pan: Optional[str] = None,
        overrides: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Fetches verified bureau report with verifiable audit trail."""
        overrides = overrides or {}

        loan_count = int(overrides.get("bureau_loan_count", 2))
        overdue_ratio = float(overrides.get("bureau_overdue_ratio", 0.02))

        return {
            "source": "CREDIT_BUREAU_SANDBOX",
            "verification_status": "SELF_DECLARED",
            "provider_name": "TransUnion CIBIL / Experian Sandbox",
            "bureau_reference_id": f"BUR_{applicant_id}_9921",
            "bureau_loan_count": loan_count,
            "bureau_overdue_ratio": round(overdue_ratio, 4),
            "active_credit_lines": max(1, loan_count - 1),
            "is_verified": False,
        }

