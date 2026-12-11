import axios from 'axios';
import type {
  AuthResponse, ApplicantProfile, AssessmentInput, AssessmentResult,
  AssessmentHistoryItem, InstitutionStatus, InstitutionMetrics,
  AdminDashboard, FairnessResult, FederatedRound, FederatedStatus, FederatedTrainResult,
  ApplicationReviewResponse, ApplicationDetail, InstitutionDecisionRecord,
  AdminUsersResponse, AdminUser, AdminInstitution, PlatformAuditResponse,
  ModelTrainingStatus, Role, SimulationInput, SimulationResult,
} from '../types';

const BASE = import.meta.env.VITE_API_URL ?? '/api';

const api = axios.create({ baseURL: BASE });

api.interceptors.request.use((cfg) => {
  const token = localStorage.getItem('credai_token');
  if (token) cfg.headers.Authorization = `Bearer ${token}`;
  return cfg;
});

api.interceptors.response.use(
  (r) => r,
  (err) => {
    if (err.response?.status === 401) {
      localStorage.removeItem('credai_token');
      localStorage.removeItem('credai_user');
      window.location.href = '/login';
    }
    return Promise.reject(err);
  }
);

// Auth
export const authRegister = (name: string, email: string, password: string) =>
  api.post<AuthResponse>('/auth/register', { name, email, password }).then(r => r.data);

export const authLogin = (email: string, password: string) =>
  api.post<AuthResponse>('/auth/login', { email, password }).then(r => r.data);

export const authLogout = () => api.post('/auth/logout');

// Applicant
export const getProfile = () =>
  api.get<ApplicantProfile>('/applicant/profile').then(r => r.data);

export const updateProfile = (data: Partial<ApplicantProfile>) =>
  api.put<ApplicantProfile>('/applicant/profile', data).then(r => r.data);

export const submitAssessment = (data: AssessmentInput) =>
  api.post<AssessmentResult>('/assessments', data).then(r => r.data);

export const getAssessments = () =>
  api.get<AssessmentHistoryItem[]>('/assessments').then(r => r.data);

export const deleteAssessment = (id: number) =>
  api.delete<{ status: string; assessment_id: number }>(`/assessments/${id}`).then(r => r.data);

export const getAssessment = (id: number) =>
  api.get<AssessmentResult>(`/assessments/${id}`).then(r => r.data);

export const getExplanation = (id: number) =>
  api.get<AssessmentHistoryItem[]>(`/assessments/${id}/explanation`).then(r => r.data);

export const simulateScore = (overrides: SimulationInput) =>
  api.post<SimulationResult>('/assessments/simulate', overrides).then(r => r.data);

// Institution
export const getInstitutionStatus = () =>
  api.get<InstitutionStatus>('/institution/status').then(r => r.data);

export const getInstitutionMetrics = () =>
  api.get<InstitutionMetrics>('/institution/metrics').then(r => r.data);

export const getInstitutionApplications = (params?: {
  skip?: number;
  limit?: number;
  pending_only?: boolean;
  risk_level?: string;
  search?: string;
}) => api.get<ApplicationReviewResponse>('/institution/applications', { params }).then(r => r.data);

export const getInstitutionApplication = (id: number) =>
  api.get<ApplicationDetail>(`/institution/applications/${id}`).then(r => r.data);

export const submitInstitutionDecision = (
  assessmentId: number,
  decision: 'APPROVED' | 'REJECTED' | 'MORE_INFO',
  notes?: string
) =>
  api.post<InstitutionDecisionRecord>(`/institution/applications/${assessmentId}/decision`, {
    assessment_id: assessmentId,
    decision,
    notes,
  }).then(r => r.data);

export const getInstitutionDecisions = () =>
  api.get<InstitutionDecisionRecord[]>('/institution/decisions').then(r => r.data);

// Admin
export const getAdminDashboard = () =>
  api.get<AdminDashboard>('/admin/dashboard').then(r => r.data);

export const getAdminUsers = (params?: {
  skip?: number;
  limit?: number;
  role?: string;
  search?: string;
}) => api.get<AdminUsersResponse>('/admin/users', { params }).then(r => r.data);

export const updateUserRole = (uid: number, role: Role) =>
  api.patch<AdminUser>(`/admin/users/${uid}/role`, { role }).then(r => r.data);

export const updateUserStatus = (uid: number, is_active: boolean) =>
  api.patch<AdminUser>(`/admin/users/${uid}/status`, { is_active }).then(r => r.data);

export const getAdminInstitutions = () =>
  api.get<AdminInstitution[]>('/admin/institutions').then(r => r.data);

export const createInstitution = (data: { name: string; type: string; status?: string }) =>
  api.post<AdminInstitution>('/admin/institutions', data).then(r => r.data);

export const updateInstitutionStatus = (iid: number, status: string, notes?: string) =>
  api.patch<AdminInstitution>(`/admin/institutions/${iid}/status`, { status, notes }).then(r => r.data);

export const getAdminAuditLogs = (params?: { skip?: number; limit?: number; action?: string }) =>
  api.get<PlatformAuditResponse>('/admin/audit-logs', { params }).then(r => r.data);

export const getAdminTrainingLogs = (limit = 50) =>
  api.get<Array<{
    training_run_id: string;
    model_version: string;
    training_status: string;
    training_started_at?: string;
    training_completed_at?: string;
    training_duration_seconds?: number;
    dataset_version?: string;
    metrics?: Record<string, unknown>;
    error_summary?: string;
    triggered_by?: string;
  }>>('/admin/training-logs', { params: { limit } }).then(r => r.data);

export const getAdminFederatedLogs = (limit = 100) =>
  api.get<Array<{
    id: number;
    run_id: string;
    round_number: number;
    status: string;
    global_model_version: string;
    participating_clients: string[];
    metrics: Record<string, unknown>;
    created_at?: string;
  }>>('/admin/federated-logs', { params: { limit } }).then(r => r.data);

export const getModelTrainingStatus = () =>
  api.get<ModelTrainingStatus>('/admin/model/training-status').then(r => r.data);

export const triggerModelRetrain = () =>
  api.post<{ status: string; model_version: string; metrics: Record<string, unknown>; model_trained_at?: string }>('/admin/train', {}, { timeout: 300_000 })
    .then(r => r.data);

export const getAdminHealth = () =>
  api.get<{ overall: string; checks: Record<string, string>; model_trained_at?: string }>('/admin/health').then(r => r.data);

export const getModelMetrics = () =>
  api.get<Record<string, unknown>>('/admin/model-metrics').then(r => r.data);

export const getFairness = () =>
  api.get<FairnessResult>('/admin/fairness').then(r => r.data);

// ---- UPI Statement & Analytics ----
export interface UpiTransaction {
  id: string;
  date: string;
  description: string;
  category: string;
  type: 'CREDIT' | 'DEBIT';
  amount: number;
  payment_mode: string;
}

export interface UpiAnalyticsResponse {
  filename: string;
  uploaded_at: string;
  source_type: string;
  provider?: string;
  total_extracted?: number;
  successfully_parsed?: number;
  unrecognized_count?: number;
  unrecognized_records?: string[];
  parsing_confidence?: number;
  warnings?: string[];
  overview: {
    total_transactions: number;
    total_received: number;
    total_spent: number;
    avg_transaction_amount: number;
    monthly_transaction_count: number;
    net_cash_flow: number;
    months_covered: number;
  };
  monthly_series: Array<{
    month: string;
    income: number;
    expenses: number;
    net_cash_flow: number;
    tx_count: number;
  }>;
  category_breakdown: Array<{ category: string; amount: number; count: number }>;
  daily_spending: Array<{ date: string; amount: number }>;
  type_breakdown: Array<{ type: string; count: number; amount: number }>;
  insights: Record<string, string>;
  transactions: UpiTransaction[];
  derived_ml_features: {
    syn_upi_txn_count_monthly: number;
    syn_avg_txn_amount: number;
    syn_txn_consistency: number;
    syn_utility_payment_reliability: number;
    syn_monthly_savings_rate: number;
    syn_income_stability_score: number;
  };
}

export const uploadUpiStatement = (file: File) => {
  const fd = new FormData();
  fd.append('file', file);
  return api.post<UpiAnalyticsResponse>('/upi/upload', fd, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }).then(r => r.data);
};

export const getUpiInsights = () =>
  api.get<UpiAnalyticsResponse>('/upi/insights').then(r => r.data);

export const deleteUpiStatement = () =>
  api.delete<{ deleted: boolean; message: string }>('/upi/statement').then(r => r.data);

// Federated
export const getFederatedStatus = () =>
  api.get<FederatedStatus>('/federated/status').then(r => r.data);

export const getFederatedRounds = () =>
  api.get<FederatedRound[]>('/federated/rounds').then(r => r.data);

export const startFederatedTraining = (rounds: number, localEpochs: number = 20) =>
  api.post<FederatedTrainResult>('/federated/train', { rounds, local_epochs: localEpochs }, { timeout: 300_000 })
    .then(r => r.data);

// Institution Local Training
export const uploadInstitutionDataset = (file: File) => {
  const fd = new FormData();
  fd.append('file', file);
  return api.post('/institution/training/datasets/upload', fd, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }).then(r => r.data);
};
export const getInstitutionDatasets = () =>
  api.get('/institution/training/datasets').then(r => r.data);
export const deleteInstitutionDataset = (dataset_id: number) =>
  api.delete(`/institution/training/datasets/${dataset_id}`).then(r => r.data);
export const startInstitutionLocalTraining = (dataset_id: number, algorithm: string, hyperparameters: Record<string, unknown> = {}) =>
  api.post('/institution/training/train', { dataset_id, algorithm, hyperparameters }).then(r => r.data);
export const getInstitutionLocalModels = () =>
  api.get('/institution/training/models').then(r => r.data);
export const activateInstitutionLocalModel = (model_id: number) =>
  api.post(`/institution/training/models/${model_id}/activate`).then(r => r.data);
export const getInstitutionFederatedStatus = () =>
  api.get('/institution/training/federated-status').then(r => r.data);

// Admin Centralized Federated Learning
export const getAdminFederatedInstitutions = () =>
  api.get('/admin/federated/institutions').then(r => r.data);
export const getAdminFederatedRounds = () =>
  api.get('/admin/federated/rounds').then(r => r.data);
export const createAdminFederatedRound = (payload: {
  selected_institution_ids: number[];
  min_participants: number;
  local_epochs: number;
  aggregation_strategy: string;
}) => api.post('/admin/federated/rounds', payload).then(r => r.data);
export const approveAdminFederatedRound = (round_id: number) =>
  api.post(`/admin/federated/rounds/${round_id}/approve`).then(r => r.data);
export const rejectAdminFederatedRound = (round_id: number) =>
  api.post(`/admin/federated/rounds/${round_id}/reject`).then(r => r.data);
export const publishAdminFederatedRound = (round_id: number) =>
  api.post(`/admin/federated/rounds/${round_id}/publish`).then(r => r.data);
