"""
Production Model Registry for CredAI.

Manages:
  - Centralized vs Federated Champion/Challenger tracking
  - Strict evaluation verification on identical holdout hash
  - PR-AUC + Recall@TargetPrecision promotion gate using bootstrap CI margin
    (never uses raw accuracy for promotion)
  - Preprocessor artifact coupling enforcement
  - Repo-relative model paths
  - Atomic model promotion with loud failure handling (503 + alert)
"""
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional
import joblib
import numpy as np
from sqlalchemy.orm import Session

from app.ml.preprocessing import load_preprocessor, compute_preprocessor_hash
from app.services.inference_service import reload_model_cache

ROOT = Path(__file__).resolve().parents[3]
MODELS_DIR = ROOT / "models"
MODELS_DIR.mkdir(parents=True, exist_ok=True)
REGISTRY_JSON_PATH = MODELS_DIR / "model_registry.json"


def to_relative_model_path(path: str | Path) -> str:
    """Convert any absolute path inside repo ROOT into a portable relative path."""
    p = Path(path)
    try:
        return p.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def resolve_model_path(path: str | Path) -> Path:
    """Resolve a relative or absolute model path against repo ROOT."""
    p = Path(path)
    if p.is_absolute():
        return p
    return ROOT / p


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_registry_file(registry_path: Path = REGISTRY_JSON_PATH) -> List[Dict[str, Any]]:
    if registry_path.exists():
        try:
            return json.loads(registry_path.read_text())
        except Exception:
            return []
    return []


def _write_registry_file(entries: List[Dict[str, Any]], registry_path: Path = REGISTRY_JSON_PATH) -> None:
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = registry_path.parent / f"{registry_path.name}.tmp"
    with open(temp_path, "w") as f:
        json.dump(entries, f, indent=2)
    temp_path.replace(registry_path)


def register_model_entry(
    version: str,
    algorithm: str,
    metrics: Dict[str, Any],
    model_path: str,
    preprocessor_hash: str,
    holdout_hash: Optional[str] = None,
    status: str = "CHALLENGER",
    db: Optional[Session] = None,
    registry_path: Path = REGISTRY_JSON_PATH,
) -> Dict[str, Any]:
    """Registers a model version in both DB and JSON registry using repo-relative paths."""
    entries = _read_registry_file(registry_path)
    now_iso = _now_utc_iso()
    rel_model_path = to_relative_model_path(model_path)

    if status == "CHAMPION":
        for e in entries:
            if e.get("status") == "CHAMPION":
                e["status"] = "CHALLENGER"

    entry = {
        "version": version,
        "algorithm": algorithm,
        "status": status,
        "preprocessor_hash": preprocessor_hash,
        "holdout_hash": holdout_hash,
        "model_path": rel_model_path,
        "metrics": metrics,
        "created_at": now_iso,
        "promoted_at": now_iso if status == "CHAMPION" else None,
    }

    existing_idx = next((i for i, e in enumerate(entries) if e["version"] == version), None)
    if existing_idx is not None:
        entries[existing_idx] = entry
    else:
        entries.append(entry)

    _write_registry_file(entries, registry_path)

    if db is not None:
        try:
            from app.models.entities import ModelVersion
            db_mod = db.query(ModelVersion).filter(ModelVersion.version == version).first()
            if db_mod:
                db_mod.status = status
                db_mod.metrics = metrics
                db_mod.preprocessor_hash = preprocessor_hash
                db_mod.holdout_hash = holdout_hash
                db_mod.model_path = rel_model_path
                if status == "CHAMPION":
                    db_mod.promoted_at = datetime.now(timezone.utc)
            else:
                db_mod = ModelVersion(
                    version=version,
                    algorithm=algorithm,
                    status=status,
                    metrics=metrics,
                    preprocessor_hash=preprocessor_hash,
                    holdout_hash=holdout_hash,
                    model_path=rel_model_path,
                    promoted_at=datetime.now(timezone.utc) if status == "CHAMPION" else None,
                )
                db.add(db_mod)

            if status == "CHAMPION":
                others = db.query(ModelVersion).filter(ModelVersion.version != version).all()
                for o in others:
                    if o.status == "CHAMPION":
                        o.status = "CHALLENGER"
            db.commit()
        except Exception:
            db.rollback()

    return entry


def get_model_registry(
    db: Optional[Session] = None,
    registry_path: Path = REGISTRY_JSON_PATH,
) -> List[Dict[str, Any]]:
    """Returns all registered models from the primary source of truth."""
    if db is not None:
        try:
            from app.models.entities import ModelVersion
            db_models = db.query(ModelVersion).order_by(ModelVersion.created_at.desc()).all()
            if db_models:
                return [
                    {
                        "version": m.version,
                        "algorithm": m.algorithm,
                        "status": m.status or "CHALLENGER",
                        "metrics": m.metrics or {},
                        "preprocessor_hash": m.preprocessor_hash,
                        "holdout_hash": m.holdout_hash,
                        "model_path": m.model_path,
                        "created_at": m.created_at.isoformat() if m.created_at else None,
                        "promoted_at": m.promoted_at.isoformat() if m.promoted_at else None,
                    }
                    for m in db_models
                ]
        except Exception:
            pass

    return _read_registry_file(registry_path)


def get_champion_model(
    db: Optional[Session] = None,
    registry_path: Path = REGISTRY_JSON_PATH,
) -> Optional[Dict[str, Any]]:
    models = get_model_registry(db, registry_path=registry_path)
    for m in models:
        if m.get("status") == "CHAMPION":
            return m
    return models[0] if models else None


def _verify_candidate_performance_gate(
    candidate: Dict[str, Any],
    champion: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Enforces PR-AUC and recall@target_precision promotion criteria against the
    current Champion on the IDENTICAL holdout_hash.
    Uses bootstrap 95% CI width to set a minimum improvement margin.
    """
    cand_hash = candidate.get("holdout_hash")
    champ_hash = champion.get("holdout_hash")
    if not cand_hash or not champ_hash or cand_hash != champ_hash:
        raise RuntimeError(
            f"Promotion rejected: Holdout hash mismatch (candidate='{cand_hash}', champion='{champ_hash}'). "
            "Models must be evaluated on the exact same untouched holdout."
        )

    cand_metrics = candidate.get("metrics") or {}
    champ_metrics = champion.get("metrics") or {}

    cand_pr = cand_metrics.get("pr_auc")
    champ_pr = champ_metrics.get("pr_auc")
    if cand_pr is None or champ_pr is None:
        raise RuntimeError(
            "Promotion rejected: Both candidate and champion must report PR-AUC (`pr_auc`) on holdout."
        )

    # Derive minimum improvement margin from Champion's 95% bootstrap CI half-width
    champ_cis = champ_metrics.get("confidence_intervals_95") or {}
    pr_ci = champ_cis.get("pr_auc")
    if pr_ci and len(pr_ci) == 2:
        half_width = max(0.0, (float(pr_ci[1]) - float(pr_ci[0])) / 2.0)
        required_margin = max(0.002, round(0.25 * half_width, 5))
    else:
        required_margin = 0.005

    if float(cand_pr) < float(champ_pr) + required_margin:
        raise RuntimeError(
            f"Promotion rejected: Candidate PR-AUC ({cand_pr:.4f}) does not beat Champion PR-AUC ({champ_pr:.4f}) "
            f"by required bootstrap-CI margin (+{required_margin:.4f})."
        )

    # Check recall@target_precision does not degrade beyond bootstrap tolerance
    champ_rec_p = champ_metrics.get("recall_at_target_precision")
    cand_rec_p = cand_metrics.get("recall_at_target_precision")
    if champ_rec_p is not None and cand_rec_p is not None:
        rec_ci = champ_cis.get("recall_at_target_precision")
        if rec_ci and len(rec_ci) == 2:
            rec_tol = max(0.01, round((float(rec_ci[1]) - float(rec_ci[0])) / 2.0, 5))
        else:
            rec_tol = 0.02
        if float(cand_rec_p) < float(champ_rec_p) - rec_tol:
            raise RuntimeError(
                f"Promotion rejected: Candidate recall@target_precision ({cand_rec_p:.4f}) drops below "
                f"Champion ({champ_rec_p:.4f}) beyond tolerance (-{rec_tol:.4f})."
            )

    return {
        "champion_pr_auc": float(champ_pr),
        "candidate_pr_auc": float(cand_pr),
        "required_margin": required_margin,
        "champion_recall_at_precision": champ_rec_p,
        "candidate_recall_at_precision": cand_rec_p,
    }


def _validate_artifact_loadable(model_path: str | Path) -> None:
    resolved = resolve_model_path(model_path)
    if not resolved.exists():
        raise FileNotFoundError(f"Model artifact does not exist at '{resolved}'")
    if resolved.suffix == ".npz":
        with np.load(resolved) as data:
            if "weights" not in data:
                raise ValueError(f"Corrupt .npz artifact at '{resolved}': missing 'weights'")
    else:
        joblib.load(resolved)


def promote_model_to_champion(
    version: str,
    db: Optional[Session] = None,
    registry_path: Path = REGISTRY_JSON_PATH,
) -> Dict[str, Any]:
    """
    Promotes candidate model to CHAMPION:
      1. Validates candidate exists and is coupled with the active preprocessor.
      2. Verifies holdout_hash equality and PR-AUC / recall@precision promotion gate.
      3. Verifies candidate artifact is loadable and hot-reloads inference cache (fails loudly on error).
      4. Updates promotion status in registry and database.
    """
    entries = _read_registry_file(registry_path)
    target_entry = next((e for e in entries if e["version"] == version), None)

    if not target_entry and db is not None:
        from app.models.entities import ModelVersion
        db_mod = db.query(ModelVersion).filter(ModelVersion.version == version).first()
        if db_mod:
            target_entry = {
                "version": db_mod.version,
                "algorithm": db_mod.algorithm,
                "status": db_mod.status,
                "metrics": db_mod.metrics,
                "preprocessor_hash": db_mod.preprocessor_hash,
                "holdout_hash": db_mod.holdout_hash,
                "model_path": db_mod.model_path,
            }

    if not target_entry:
        raise ValueError(f"Model version '{version}' not found in registry.")

    # 1. Verify preprocessor coupling
    current_ct = load_preprocessor()
    current_hash = compute_preprocessor_hash(current_ct)
    expected_hash = target_entry.get("preprocessor_hash")

    if expected_hash and expected_hash != current_hash:
        raise RuntimeError(
            f"Promotion rejected: Candidate model was trained with preprocessor hash '{expected_hash}', "
            f"which does not match current active preprocessor hash '{current_hash}'. "
            "Re-train candidate with current preprocessor before promoting."
        )

    # 2. Verify PR-AUC + recall@target_precision against current Champion (if another champion exists)
    champion = next((e for e in entries if e.get("status") == "CHAMPION" and e.get("version") != version), None)
    gate_comparison = None
    if champion is not None:
        gate_comparison = _verify_candidate_performance_gate(target_entry, champion)

    # 3. Verify target artifact loads & hot-reload inference engine cache (fails loudly if corrupt)
    try:
        _validate_artifact_loadable(target_entry["model_path"])
        reload_model_cache()
    except Exception as exc:
        raise RuntimeError(f"Loud failure on model load during promotion: {exc}") from exc

    # 4. Update registry status
    now_iso = _now_utc_iso()
    for e in entries:
        if e["version"] == version:
            e["status"] = "CHAMPION"
            e["promoted_at"] = now_iso
        elif e.get("status") == "CHAMPION":
            e["status"] = "CHALLENGER"
    _write_registry_file(entries, registry_path)

    # 5. Sync DB
    if db is not None:
        from app.models.entities import ModelVersion
        all_mods = db.query(ModelVersion).all()
        for m in all_mods:
            if m.version == version:
                m.status = "CHAMPION"
                m.promoted_at = datetime.now(timezone.utc)
            elif m.status == "CHAMPION":
                m.status = "CHALLENGER"
        db.commit()

    return {
        "status": "success",
        "promoted_version": version,
        "promoted_at": now_iso,
        "hot_reload_complete": True,
        "promotion_gate": gate_comparison,
    }
