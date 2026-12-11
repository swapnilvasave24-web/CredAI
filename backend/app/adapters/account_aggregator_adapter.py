"""
RBI Account Aggregator (AA) Sandbox Provider Adapter.

Simulates an RBI-regulated Account Aggregator (e.g. Setu / Sahamati / Finvu).
Fetches consented, tamper-proof digital transaction indicators and cashflow telemetry.
"""
from typing import Dict, Any, Optional
import datetime as dt


class AccountAggregatorSandboxAdapter:
    def __init__(self, sandbox_mode: bool = True):
        self.sandbox_mode = sandbox_mode

    def fetch_consented_financial_telemetry(
        self,
        applicant_id: int,
        consent_handle: str,
        overrides: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Fetches consented banking cash-flow indicators from FIU/FIP sandbox."""
        overrides = overrides or {}

        return {
            "source": "ACCOUNT_AGGREGATOR_SANDBOX",
            "verification_status": "SELF_DECLARED",
            "consent_handle": consent_handle,
            "fip_provider": "State Bank of India / HDFC Bank (FIU Linked)",
            "syn_upi_txn_count_monthly": float(overrides.get("syn_upi_txn_count_monthly", 35.0)),
            "syn_avg_txn_amount": float(overrides.get("syn_avg_txn_amount", 1250.0)),
            "syn_txn_consistency": float(overrides.get("syn_txn_consistency", 0.88)),
            "syn_utility_payment_reliability": float(overrides.get("syn_utility_payment_reliability", 0.95)),
            "syn_monthly_savings_rate": float(overrides.get("syn_monthly_savings_rate", 0.16)),
            "syn_income_stability_score": float(overrides.get("syn_income_stability_score", 0.82)),
            "verified_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "is_verified": False,
        }

