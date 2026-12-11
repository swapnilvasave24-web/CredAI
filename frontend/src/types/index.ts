// src/types/index.ts
export type Role = 'APPLICANT' | 'INSTITUTION' | 'ADMIN';

export interface AuthResponse {
  access_token: string;
  token_type: string;
  role: Role;
  name: string;
  user_id: number;
}

export interface ApplicantProfile {
  id: number;
  user_id: number;
  age: number | null;
  employment_type: string | null;
  education_level: string | null;
  family_status: string | null;
  housing_type: string | null;
  employment_years: number | null;
}

export interface ShapContributor {
  feature: string;
  friendly_label: string;
  shap_value: number;
  contribution_type: 'increases_risk' | 'decreases_risk';
  is_synthetic: boolean;
}

export interface AssessmentResult {
  id: number;
  credit_score: number;
  risk_level: 'LOW_RISK' | 'MEDIUM_RISK' | 'HIGH_RISK';
  default_probability: number;
  recommendation: 'ELIGIBLE' | 'REVIEW_REQUIRED' | 'NOT_ELIGIBLE';
  model_version: string;
  top_contributors: ShapContributor[];
  created_at: string;
}

export interface AssessmentHistoryItem {
  id: number;
  credit_score: number;
  risk_level: string;
  recommendation: string;
  model_version: string;
  default_probability: number;
  created_at: string;
}

export interface AssessmentInput {
  monthly_income: number;
  requested_credit_amount: number;
  monthly_annuity: number;
  bureau_loan_count: number;
  bureau_overdue_ratio: number;
  prev_application_count: number;
  prev_approval_rate: number;
  installment_late_ratio: number;
  installment_avg_days_late: number;
  ext_source_1: number;
  ext_source_2: number;
  ext_source_3: number;
  syn_upi_txn_count_monthly: number;
  syn_avg_txn_amount: number;
  syn_txn_consistency: number;
  syn_utility_payment_reliability: number;
  syn_monthly_savings_rate: number;
  syn_income_stability_score: number;
  consent_granted?: boolean;
  loan_tenure_months?: number;
  annual_interest_rate?: number;
}

export interface InstitutionStatus {
  institution_name: string;
  institution_type?: string;
  institution_status?: string;
  client_id: string;
  latest_federated_round: number | null;
  latest_round_status?: string;
  global_model_version: string | null;
  total_applications_on_platform?: number;
  decisions_made_by_this_institution?: number;
  local_dataset_stats: {
    n_train: number;
    n_val: number;
    target_rate_train: number | null;
    target_rate_val: number | null;
  };
}

export interface InstitutionMetrics {
  institution_name: string;
  client_id: string;
  local_metrics: {
    local_loss: number;
    local_pr_auc?: number;
    local_roc_auc?: number;
    local_balanced_accuracy?: number;
    n_samples: number;
  };
  global_metrics: {
    pr_auc: number;
    roc_auc: number;
    balanced_accuracy: number;
    f1: number;
  };
}

export interface AdminDashboard {
  total_applicants: number;
  total_institutions: number;
  total_assessments: number;
  total_users: number;
  total_decisions?: number;
  current_global_model_version?: string | null;
  latest_federated_round?: number | null;
  system_status: string;
  centralized_metrics: Record<string, number> | null;
  federated_metrics: Record<string, number> | null;
  data_mode: string;
  model_trained_at?: string | null;
}

export interface FairnessResult {
  group_attribute: string;
  group_metrics: Record<string, { n: number; approval_rate: number; true_positive_rate: number }>;
  demographic_parity_difference: number;
  equal_opportunity_difference: number;
  note: string;
}

export interface FederatedRound {
  id?: number;
  run_id?: string;
  round_number: number;
  status: string;
  global_model_version: string;
  participating_clients: string[] | string;
  metrics: {
    global_metrics?: {
      roc_auc?: number;
      pr_auc?: number;
      log_loss?: number;
      brier_score?: number;
    };
    client_metrics?: Record<string, { loss?: number; n_samples?: number; roc_auc?: number }>;
    differential_privacy?: {
      epsilon?: number;
      delta?: number;
      clip_norm?: number;
      noise_multiplier?: number;
    };
  } | Record<string, any>;
  created_at: string;
}

export interface FederatedStatus {
  status: string;
  run_id?: string | null;
  latest_round?: number | null;
  global_model_version?: string | null;
  global_metrics?: {
    roc_auc?: number;
    pr_auc?: number;
    log_loss?: number;
    brier_score?: number;
  } | null;
  differential_privacy?: {
    epsilon?: number;
    delta?: number;
    clip_norm?: number;
    noise_multiplier?: number;
  } | null;
  participating_clients?: string[];
}

export interface FederatedTrainResult {
  global_model_version: string;
  rounds_completed: number;
  final_global_metrics: Record<string, number>;
  round_history: Array<{ round: number; global_metrics: Record<string, number> }>;
}

export interface InstitutionDecisionRecord {
  id: number;
  assessment_id: number;
  institution_id: number;
  institution_name: string;
  decision: 'APPROVED' | 'REJECTED' | 'MORE_INFO';
  notes?: string | null;
  decided_at: string;
  decided_by: string;
  assessment_score?: number;
  risk_level?: string;
  disclaimer?: string;
}

export interface ApplicationReviewItem {
  id: number;
  applicant_name: string;
  credit_score: number;
  risk_level: string;
  recommendation: string;
  default_probability: number;
  model_version: string;
  created_at?: string;
  institution_decision?: InstitutionDecisionRecord | null;
}

export interface ApplicationReviewResponse {
  total: number;
  skip: number;
  limit: number;
  items: ApplicationReviewItem[];
}

export interface ApplicationDetail extends ApplicationReviewItem {
  top_contributors: Array<{
    friendly_label: string;
    contribution_type: 'increases_risk' | 'decreases_risk';
    shap_value: number;
    is_synthetic?: boolean;
  }>;
  disclaimer?: string;
}

export interface AdminUser {
  id: number;
  name: string;
  email: string;
  role: Role;
  is_active: boolean;
  institution_name?: string | null;
  created_at?: string;
}

export interface AdminUsersResponse {
  total: number;
  skip: number;
  limit: number;
  items: AdminUser[];
}

export interface AdminInstitution {
  id: number;
  name: string;
  type: string;
  status: string;
  reviewer_name?: string | null;
  review_notes?: string | null;
  reviewed_at?: string | null;
  user_count: number;
}

export interface PlatformAuditItem {
  id: number;
  actor_id?: number | null;
  actor_email?: string | null;
  action: string;
  target_type: string;
  target_id?: string | null;
  details?: Record<string, unknown> | null;
  created_at?: string;
}

export interface PlatformAuditResponse {
  total: number;
  skip: number;
  limit: number;
  items: PlatformAuditItem[];
}

export interface ModelTrainingStatus {
  current_model_version: string;
  training_status: string;
  last_successful_training_at: string | null;
  latest_attempt_started_at: string | null;
  latest_attempt_completed_at: string | null;
  training_duration_seconds: number | null;
  training_run_id: string | null;
  dataset_version: string | null;
  metrics: Record<string, unknown> | null;
  timestamp_source: string;
  error_summary?: string | null;
}

export interface SimulationInput {
  monthly_income?: number;
  requested_credit_amount?: number;
  monthly_annuity?: number;
  syn_upi_txn_count_monthly?: number;
  syn_txn_consistency?: number;
  syn_utility_payment_reliability?: number;
  syn_monthly_savings_rate?: number;
  syn_income_stability_score?: number;
  bureau_overdue_ratio?: number;
  installment_late_ratio?: number;
}

export interface SimulationResult {
  original_score: number;
  simulated_score: number;
  score_delta: number;
  original_risk_level: string;
  simulated_risk_level: string;
  original_default_probability: number;
  simulated_default_probability: number;
  original_recommendation: string;
  simulated_recommendation: string;
  insights: string[];
}

