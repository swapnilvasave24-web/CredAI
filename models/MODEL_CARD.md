# Model Card: CredAI Credit Risk Estimator

> **SYNTHETIC DATA WARNING:** Metrics below are computed on synthetic Home-Credit-schema data and **do not represent real-world lending performance**.

**Model Version:** `xgb-centralized-v2`  
**Data Source:** `SYNTHETIC (Home Credit Schema Prototype)`  
**Generated At:** `2026-12-06T10:54:21Z`  
**Preprocessor Coupling Hash:** `025cca8e7dbb4ecb`  

---

## 1. Model Details
- **Architecture:** Gradient Boosted Decision Trees (XGBoost) + Platt Calibration
- **Framework Versions:** xgboost 2.1.1, scikit-learn 1.5.1
- **Threshold Rule:** `max_recall_subject_to_precision>=0.50` (`decision_threshold = 0.3142`)
- **Tuning:** Stratified 5-Fold CV optimizing PR-AUC (`cv_best_pr_auc = 0.630831`)

## 2. Intended Use & Boundaries
- **Primary Use:** Privacy-preserving credit risk decision-support for human underwriting review.
- **Intended Users:** Financial institutions, risk analysts, compliance officers, and loan applicants.
- **Strict Out-of-Scope Uses:**
  - Automated denial of credit without human-in-the-loop review.
  - Use as an official CIBIL, FICO, or bureau credit score.
  - Claiming performance on synthetic data reflects real-world production performance.

## 3. Data Splits & Leakage Prevention
- **Split Strategy:** Shared unified holdout split (`stratified_holdout`)
- **Train Pool Size:** 16000 rows (partitioned into disjoint `train_fit`, `early_stop`, `calibration`, `threshold` splits)
- **Untouched Evaluation Holdout:** 4000 rows
- **Holdout Identifier Hash:** `a65cb559af06ce6b`

## 4. Quantitative Evaluation (Untouched Holdout, 95% Bootstrap CIs)
| Metric | Value | 95% Bootstrap CI | Role |
|---|---|---|---|
| **PR-AUC (Average Precision)** | `0.6169` | `[0.5825, 0.6607]` | **Primary Selection Metric** |
| **ROC-AUC** | `0.8998` | `[0.8865, 0.9132]` | Secondary Ranking Metric |
| **Recall @ Precision >= 0.50** | `0.7120` | `[0.6635, 0.7655]` | Operating Point Utility |
| **Precision** | `0.5342` | `[0.5000, 0.5682]` | Operating Point Precision |
| **Recall** | `0.6880` | `[0.6437, 0.7281]` | Operating Point Recall |
| **F1 Score** | `0.6014` | `[0.5717, 0.6314]` | Operating Point Balance |
| **Balanced Accuracy** | `0.8011` | `[0.7796, 0.8204]` | Imbalance-Aware Threshold Metric |
| **Brier Score** | `0.07146` | `[0.06630, 0.07697]` | Calibration Loss |
| **Expected Calibration Error (ECE)** | `0.01248` | `[0.01027, 0.02273]` | Probability Calibration |

*Informational Note:* Positive default prevalence in holdout is `0.125`; raw classification accuracy is omitted from selection/promotion because a trivial majority-class predictor scores `0.8750`.

### Baseline Comparison (Identical Holdout)
| Model | PR-AUC | ROC-AUC | Precision | Recall | Recall@P>=0.50 | Balanced Acc |
|---|---|---|---|---|---|---|
| **XGBoost (Calibrated)** | `0.6169` | `0.8998` | `0.5342` | `0.6880` | `0.7120` | `0.8011` |
| **Logistic Regression** | `0.6342` | `0.9082` | `0.4979` | `0.7120` | `0.7060` | `0.8047` |
| **Majority-Class Baseline** | `0.1250` | `0.5000` | `0.0000` | `0.0000` | `0.0000` | `0.5000` |

> Plain LogisticRegression outperforms XGBoost on PR-AUC (0.6342 vs 0.6169); inspect tuning or features.

## 5. Model Stability & Drift Monitoring
- **Current Drift Status:** `STABLE`
- **Mean PSI:** `0.0029`
- **Max PSI:** `0.0055`

## 6. Fairness & Explainability
- **Demographic Parity Difference:** `0.0`
- **Equal Opportunity Difference:** `0.0651`
- **Adverse Action Reasons:** Driven strictly by per-prediction TreeSHAP values.
