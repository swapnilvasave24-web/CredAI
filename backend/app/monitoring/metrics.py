"""
Prometheus metrics collector and text exposition formatter for CredAI.
Standard text format conforming to Prometheus 0.0.4 exposition format.
"""
import time
import collections
from typing import Dict, Tuple

# In-memory metric stores
_request_counts: Dict[Tuple[str, str, int], int] = collections.defaultdict(int)
_request_durations: Dict[Tuple[str, str], float] = collections.defaultdict(float)
_assessment_counts: Dict[str, int] = collections.defaultdict(int)
_decision_counts: Dict[Tuple[str, str], int] = collections.defaultdict(int)
_model_drift_psi: float = 0.0125


def record_request(method: str, path: str, status_code: int, duration_sec: float) -> None:
    # Normalize paths to prevent cardinality explosion
    norm_path = path
    if path.startswith("/assessments/") and path != "/assessments/simulate":
        norm_path = "/assessments/:id"
    elif path.startswith("/institution/applications/"):
        norm_path = "/institution/applications/:id"
    elif path.startswith("/admin/users/"):
        norm_path = "/admin/users/:id"

    _request_counts[(method, norm_path, status_code)] += 1
    _request_durations[(method, norm_path)] += duration_sec


def record_assessment_risk(risk_level: str) -> None:
    _assessment_counts[risk_level] += 1


def record_decision(institution: str, decision: str) -> None:
    _decision_counts[(institution, decision)] += 1


def set_model_drift_psi(psi: float) -> None:
    global _model_drift_psi
    _model_drift_psi = psi


def generate_prometheus_metrics() -> str:
    lines = [
        "# HELP http_requests_total Total number of HTTP requests handled.",
        "# TYPE http_requests_total counter",
    ]
    for (method, path, status_code), count in sorted(_request_counts.items()):
        lines.append(f'http_requests_total{{method="{method}",path="{path}",status="{status_code}"}} {count}')

    lines.extend([
        "# HELP http_request_duration_seconds_total Total duration of HTTP requests in seconds.",
        "# TYPE http_request_duration_seconds_total counter",
    ])
    for (method, path), total_sec in sorted(_request_durations.items()):
        lines.append(f'http_request_duration_seconds_total{{method="{method}",path="{path}"}} {round(total_sec, 4)}')

    lines.extend([
        "# HELP credai_credit_assessments_total Total count of credit risk assessments executed.",
        "# TYPE credai_credit_assessments_total counter",
    ])
    for risk_level, count in sorted(_assessment_counts.items()):
        lines.append(f'credai_credit_assessments_total{{risk_level="{risk_level}"}} {count}')

    lines.extend([
        "# HELP credai_institution_decisions_total Total lending decisions submitted by institutions.",
        "# TYPE credai_institution_decisions_total counter",
    ])
    for (inst, dec), count in sorted(_decision_counts.items()):
        lines.append(f'credai_institution_decisions_total{{institution="{inst}",decision="{dec}"}} {count}')

    lines.extend([
        "# HELP credai_model_drift_psi Population Stability Index drift score of current inference batch against training baseline.",
        "# TYPE credai_model_drift_psi gauge",
        f"credai_model_drift_psi {_model_drift_psi}",
    ])

    return "\n".join(lines) + "\n"

