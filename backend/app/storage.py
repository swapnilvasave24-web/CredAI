"""Centralized, absolute, path-traversal-safe storage configuration for CredAI."""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATA_DIR = Path(os.getenv("CREDAI_DATA_DIR", str(PROJECT_ROOT / "data"))).resolve()
MODELS_DIR = Path(os.getenv("CREDAI_MODELS_DIR", str(PROJECT_ROOT / "models"))).resolve()
LOGS_DIR = Path(os.getenv("CREDAI_LOGS_DIR", str(PROJECT_ROOT / "logs"))).resolve()


def safe_join(base_dir: Path, *parts: str) -> Path:
    """Safely join path segments under base_dir, blocking path traversal."""
    base_resolved = base_dir.resolve()
    candidate = base_resolved.joinpath(*parts).resolve()
    if not candidate.is_relative_to(base_resolved):
        raise ValueError(f"Path traversal blocked: '{parts}' escapes '{base_resolved}'.")
    return candidate


def ensure_storage_directories(
    data_dir: Path | None = None,
    models_dir: Path | None = None,
    logs_dir: Path | None = None,
) -> None:
    """Validate and create required storage directories on startup."""
    d_root = (data_dir or DATA_DIR).resolve()
    m_root = (models_dir or MODELS_DIR).resolve()
    l_root = (logs_dir or LOGS_DIR).resolve()

    for p in (
        d_root / "raw",
        d_root / "processed",
        d_root / "federated",
        d_root / "upi_uploads",
        m_root / "institutions",
        m_root / "global_federated" / "rounds",
        m_root / "global_federated" / "global_models",
        m_root / "global_federated" / "deployments",
        m_root / "centralized",
        l_root / "training",
        l_root / "federated",
        l_root / "inference",
    ):
        p.mkdir(parents=True, exist_ok=True)


def get_institution_dirs(institution_id: int, base_models_dir: Path | None = None) -> dict[str, Path]:
    """Return isolated storage directories for an authenticated institution ID."""
    if int(institution_id) <= 0:
        raise ValueError("Invalid institution_id.")
    root = (base_models_dir or MODELS_DIR).resolve()
    inst_root = safe_join(root, "institutions", f"institution_{int(institution_id)}")
    dirs = {
        "root": inst_root,
        "datasets": safe_join(inst_root, "datasets"),
        "preprocessing": safe_join(inst_root, "preprocessing"),
        "models": safe_join(inst_root, "models"),
        "training_history": safe_join(inst_root, "training_history"),
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    return dirs


def get_global_federated_dirs(base_models_dir: Path | None = None) -> dict[str, Path]:
    """Return centralized federated learning storage directories."""
    root = (base_models_dir or MODELS_DIR).resolve()
    fed_root = safe_join(root, "global_federated")
    dirs = {
        "root": fed_root,
        "rounds": safe_join(fed_root, "rounds"),
        "global_models": safe_join(fed_root, "global_models"),
        "deployments": safe_join(fed_root, "deployments"),
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    return dirs
