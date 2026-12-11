import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Users, Building2, Cpu, ShieldAlert, CheckCircle2, History, Activity, Database,
  Search, Play, ShieldCheck, RefreshCw, AlertTriangle, UserX, UserCheck,
  Check, X, FileText, HeartPulse, Clock, Sparkles
} from 'lucide-react';
import {
  getAdminDashboard, getFairness, startFederatedTraining, getFederatedRounds,
  getAdminUsers, updateUserRole, updateUserStatus, getAdminInstitutions,
  createInstitution, updateInstitutionStatus, getAdminAuditLogs,
  getAdminTrainingLogs, getAdminFederatedLogs,
  getModelTrainingStatus, triggerModelRetrain, getAdminHealth
} from '../services/api';
import type { Role } from '../types';
import { StatCard, SkeletonCard, SectionHeader, Spinner, ErrorMessage } from '../components/UI';
import { useAuth } from '../context/AuthContext';
import FederatedNetworkVisualizer from '../components/FederatedNetworkVisualizer';

export default function AdminDashboard() {
  const qc = useQueryClient();
  const { user: currentUser } = useAuth();

  const [activeTab, setActiveTab] = useState<'overview' | 'users' | 'institutions' | 'models' | 'audit' | 'health'>('overview');

  // Federated training state
  const [rounds, setRounds] = useState(3);

  // User management state
  const [userSearch, setUserSearch] = useState('');
  const [userRoleFilter, setUserRoleFilter] = useState<string>('');
  const [userPage, setUserPage] = useState(0);

  // Institution management state
  const [showAddInstModal, setShowAddInstModal] = useState(false);
  const [newInstName, setNewInstName] = useState('');
  const [newInstType, setNewInstType] = useState('Bank');
  const [selectedInstForReview, setSelectedInstForReview] = useState<number | null>(null);
  const [instReviewStatus, setInstReviewStatus] = useState('ACTIVE');
  const [instReviewNotes, setInstReviewNotes] = useState('');

  // Audit filter state
  const [auditActionFilter, setAuditActionFilter] = useState('');

  // Queries
  const { data: dash, isLoading: l1 } = useQuery({ queryKey: ['admin-dashboard'], queryFn: getAdminDashboard });
  const { data: fairness } = useQuery({ queryKey: ['admin-fairness'], queryFn: getFairness });
  const { data: fedRounds } = useQuery({ queryKey: ['fed-rounds'], queryFn: getFederatedRounds });
  const { data: trainingStatus, isLoading: lTrain } = useQuery({
    queryKey: ['admin-training-status'],
    queryFn: getModelTrainingStatus,
    refetchInterval: 5000,
  });

  const { data: usersData, isLoading: lUsers } = useQuery({
    queryKey: ['admin-users', userPage, userRoleFilter, userSearch],
    queryFn: () => getAdminUsers({ skip: userPage * 20, limit: 20, role: userRoleFilter || undefined, search: userSearch || undefined }),
    enabled: activeTab === 'users',
  });

  const { data: institutions, isLoading: lInsts } = useQuery({
    queryKey: ['admin-institutions'],
    queryFn: getAdminInstitutions,
    enabled: activeTab === 'institutions' || activeTab === 'overview',
  });

  const { data: auditLogs, isLoading: lAudit } = useQuery({
    queryKey: ['admin-audit-logs', auditActionFilter],
    queryFn: () => getAdminAuditLogs({ skip: 0, limit: 50, action: auditActionFilter || undefined }),
    enabled: activeTab === 'audit',
  });

  const { data: trainingLogs, isLoading: lTrainLogs } = useQuery({
    queryKey: ['admin-training-logs'],
    queryFn: () => getAdminTrainingLogs(50),
    enabled: activeTab === 'audit',
  });

  const { data: federatedLogs, isLoading: lFedLogs } = useQuery({
    queryKey: ['admin-federated-logs'],
    queryFn: () => getAdminFederatedLogs(100),
    enabled: activeTab === 'audit',
  });

  const { data: health, isLoading: lHealth } = useQuery({
    queryKey: ['admin-health'],
    queryFn: getAdminHealth,
    enabled: activeTab === 'health',
  });

  // Mutations
  const retrainMutation = useMutation({
    mutationFn: triggerModelRetrain,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['admin-training-status'] });
      qc.invalidateQueries({ queryKey: ['admin-dashboard'] });
      qc.invalidateQueries({ queryKey: ['admin-audit-logs'] });
      qc.invalidateQueries({ queryKey: ['admin-training-logs'] });
      qc.invalidateQueries({ queryKey: ['admin-federated-logs'] });
      qc.invalidateQueries({ queryKey: ['admin-health'] });
    },
  });

  const fedTrainMutation = useMutation({
    mutationFn: () => startFederatedTraining(rounds),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['admin-dashboard'] });
      qc.invalidateQueries({ queryKey: ['fed-rounds'] });
      qc.invalidateQueries({ queryKey: ['admin-audit-logs'] });
      qc.invalidateQueries({ queryKey: ['admin-training-logs'] });
      qc.invalidateQueries({ queryKey: ['admin-federated-logs'] });
    },
  });

  const userRoleMutation = useMutation({
    mutationFn: ({ uid, role }: { uid: number; role: Role }) => updateUserRole(uid, role),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['admin-users'] });
      qc.invalidateQueries({ queryKey: ['admin-audit-logs'] });
      qc.invalidateQueries({ queryKey: ['admin-training-logs'] });
      qc.invalidateQueries({ queryKey: ['admin-federated-logs'] });
    },
  });

  const userStatusMutation = useMutation({
    mutationFn: ({ uid, is_active }: { uid: number; is_active: boolean }) => updateUserStatus(uid, is_active),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['admin-users'] });
      qc.invalidateQueries({ queryKey: ['admin-audit-logs'] });
      qc.invalidateQueries({ queryKey: ['admin-training-logs'] });
      qc.invalidateQueries({ queryKey: ['admin-federated-logs'] });
    },
  });

  const createInstMutation = useMutation({
    mutationFn: () => createInstitution({ name: newInstName, type: newInstType, status: 'ACTIVE' }),
    onSuccess: () => {
      setShowAddInstModal(false);
      setNewInstName('');
      qc.invalidateQueries({ queryKey: ['admin-institutions'] });
      qc.invalidateQueries({ queryKey: ['admin-dashboard'] });
      qc.invalidateQueries({ queryKey: ['admin-audit-logs'] });
      qc.invalidateQueries({ queryKey: ['admin-training-logs'] });
      qc.invalidateQueries({ queryKey: ['admin-federated-logs'] });
    },
  });

  const updateInstStatusMutation = useMutation({
    mutationFn: () => {
      if (!selectedInstForReview) throw new Error('No institution selected');
      return updateInstitutionStatus(selectedInstForReview, instReviewStatus, instReviewNotes);
    },
    onSuccess: () => {
      setSelectedInstForReview(null);
      setInstReviewNotes('');
      qc.invalidateQueries({ queryKey: ['admin-institutions'] });
      qc.invalidateQueries({ queryKey: ['admin-dashboard'] });
      qc.invalidateQueries({ queryKey: ['admin-audit-logs'] });
      qc.invalidateQueries({ queryKey: ['admin-training-logs'] });
      qc.invalidateQueries({ queryKey: ['admin-federated-logs'] });
    },
  });

  // Helper formatting for timestamps (Section 4.1: UTC to local + relative)
  const formatTimeInfo = (isoStr: string | null | undefined) => {
    if (!isoStr) return { local: 'Not recorded', relative: 'Unknown' };
    const date = new Date(isoStr);
    if (isNaN(date.getTime())) return { local: 'Not recorded', relative: 'Unknown' };

    const local = date.toLocaleString(undefined, {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      timeZoneName: 'short',
    });

    const diffMs = Date.now() - date.getTime();
    const diffMins = Math.floor(diffMs / 60000);
    const diffHours = Math.floor(diffMins / 60);
    const diffDays = Math.floor(diffHours / 24);

    let relative = '';
    if (diffMins < 1) relative = 'just now';
    else if (diffMins < 60) relative = `${diffMins} min ago`;
    else if (diffHours < 24) relative = `${diffHours} hr ago`;
    else relative = `${diffDays} days ago`;

    return { local, relative };
  };

  if (l1) {
    return (
      <div className="space-y-6">
        <SkeletonCard className="h-20" />
        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <SkeletonCard className="h-28" /><SkeletonCard className="h-28" />
          <SkeletonCard className="h-28" /><SkeletonCard className="h-28" />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-8">
      {/* Page Header */}
      <SectionHeader
        title="Platform Governance & Telemetry"
        subtitle="Manage users, verify institutions, oversee persistent machine learning training, and audit platform activity."
      />

      {/* Top Telemetry Grid */}
      <div className="grid sm:grid-cols-2 lg:grid-cols-5 gap-4">
        <StatCard label="Total Users" value={dash?.total_users ?? 0} color="blue" sub="Platform accounts" />
        <StatCard label="Applicants" value={dash?.total_applicants ?? 0} color="emerald" sub="Credit applicants" />
        <StatCard label="Institutions" value={dash?.total_institutions ?? 0} color="purple" sub="Participating nodes" />
        <StatCard label="Assessments" value={dash?.total_assessments ?? 0} color="amber" sub="Real evaluations" />
        <StatCard label="System Status" value={dash?.system_status ?? 'OPERATIONAL'} color={dash?.system_status === 'OPERATIONAL' ? 'emerald' : 'rose'} sub="Engine health" />
      </div>

      {/* Tab Navigation */}
      <div className="flex border-b border-white/[0.06] gap-2 pt-2 overflow-x-auto">
        {[
          { id: 'overview', label: 'Platform Overview', icon: Cpu },
          { id: 'users', label: 'User Management', icon: Users },
          { id: 'institutions', label: 'Institution Governance', icon: Building2 },
          { id: 'models', label: 'Model Registry & Retraining', icon: RefreshCw },
          { id: 'audit', label: 'Audit Trail', icon: FileText },
          { id: 'health', label: 'System Health', icon: HeartPulse },
        ].map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            onClick={() => setActiveTab(id as any)}
            className={`px-4 py-2.5 text-sm font-semibold transition-colors border-b-2 flex items-center gap-2 whitespace-nowrap ${
              activeTab === id
                ? 'border-indigo-500 text-indigo-400'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            <Icon size={16} />
            {label}
          </button>
        ))}
      </div>

      {/* TAB 1: OVERVIEW */}
      {activeTab === 'overview' && (
        <div className="space-y-8">
          {/* Baseline vs Federated Models */}
          <div className="grid lg:grid-cols-2 gap-6">
            {/* Centralized Baseline */}
            <div className="card p-6 space-y-4">
              <div className="flex items-center justify-between border-b border-white/[0.06] pb-3">
                <div className="flex items-center gap-2.5">
                  <Cpu size={18} className="text-indigo-400" />
                  <div>
                    <h2 className="font-bold text-white text-base">Centralized Baseline (XGBoost)</h2>
                    <p className="text-xs text-slate-400">Production model trained on pooled dataset</p>
                  </div>
                </div>
                <span className="text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 rounded bg-indigo-500/10 text-indigo-300 border border-indigo-500/20">
                  {trainingStatus?.current_model_version ?? 'xgb-centralized-v2'}
                </span>
              </div>

              {dash?.centralized_metrics ? (
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                  {Object.entries(dash.centralized_metrics)
                    .filter(([k]) => ['pr_auc', 'roc_auc', 'f1', 'precision', 'recall', 'balanced_accuracy', 'recall_at_target_precision'].includes(k))
                    .map(([k, v]) => (
                      <div key={k} className="p-3 rounded-xl border border-white/[0.06] bg-slate-900/40">
                        <span className="text-[10px] font-medium text-slate-400 uppercase tracking-wider block">
                          {k.replace(/_/g, ' ')}
                        </span>
                        <span className="text-base font-bold font-mono text-slate-200 mt-1 block">
                          {typeof v === 'number' ? v.toFixed(4) : String(v)}
                        </span>
                      </div>
                    ))}
                </div>
              ) : (
                <p className="text-sm text-slate-500 py-4">No centralized metrics calculated.</p>
              )}
            </div>

            {/* Federated Global Model */}
            <div className="card p-6 space-y-4">
              <div className="flex items-center justify-between border-b border-white/[0.06] pb-3">
                <div className="flex items-center gap-2.5">
                  <Building2 size={18} className="text-emerald-400" />
                  <div>
                    <h2 className="font-bold text-white text-base">Federated Global Model (FedAvg)</h2>
                    <p className="text-xs text-slate-400">Aggregated parameters across private node partitions</p>
                  </div>
                </div>
                <span className="text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-300 border border-emerald-500/20">
                  {dash?.current_global_model_version ?? 'FedAvg v1'}
                </span>
              </div>

              {dash?.federated_metrics ? (
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                  {Object.entries(dash.federated_metrics)
                    .filter(([k, v]) => ['pr_auc', 'roc_auc', 'f1', 'precision', 'recall', 'balanced_accuracy', 'recall_at_target_precision'].includes(k) && typeof v === 'number')
                    .map(([k, v]) => (
                    <div key={k} className="p-3 rounded-xl border border-white/[0.06] bg-slate-900/40">
                      <span className="text-[10px] font-medium text-slate-400 uppercase tracking-wider block">
                        {k.replace(/_/g, ' ')}
                      </span>
                      <span className="text-base font-bold font-mono text-emerald-300 mt-1 block">
                        {typeof v === 'number' ? (v < 1 && v > 0 ? v.toFixed(4) : v) : String(v)}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-sm text-slate-500 py-4">No federated training rounds run yet.</p>
              )}
            </div>
          </div>

          {/* Algorithmic Fairness Section */}
          <div className="card p-6 space-y-4">
            <div className="flex items-center justify-between border-b border-white/[0.06] pb-3">
              <div className="flex items-center gap-2.5">
                <ShieldAlert size={18} className="text-indigo-400" />
                <div>
                  <h2 className="font-bold text-white text-base">Algorithmic Fairness & Bias Audit</h2>
                  <p className="text-xs text-slate-400">Disparity analysis across protected cohorts</p>
                </div>
              </div>
            </div>

            {fairness ? (
              <div className="space-y-4">
                <div className="grid sm:grid-cols-2 gap-4">
                  {Object.entries(fairness.group_metrics).map(([group, m]) => (
                    <div key={group} className="rounded-xl border border-white/[0.06] bg-slate-900/30 p-4 space-y-2">
                      <div className="flex items-center justify-between border-b border-white/[0.04] pb-2">
                        <span className="text-sm font-bold text-slate-200">Cohort: {group}</span>
                        <span className="text-xs font-mono text-slate-400 bg-slate-800 px-2 py-0.5 rounded">N = {m.n}</span>
                      </div>
                      <div className="space-y-1.5 text-xs">
                        <div className="flex justify-between text-slate-400">
                          <span>Approval Rate</span>
                          <span className="font-mono text-slate-200 font-semibold">{(m.approval_rate * 100).toFixed(2)}%</span>
                        </div>
                        <div className="flex justify-between text-slate-400">
                          <span>True Positive Rate (TPR)</span>
                          <span className="font-mono text-slate-200 font-semibold">{(m.true_positive_rate * 100).toFixed(2)}%</span>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="grid sm:grid-cols-2 gap-4 text-xs">
                  <div className="p-3 rounded-xl border border-white/[0.06] bg-slate-900/40 flex justify-between items-center">
                    <span className="text-slate-400">Demographic Parity Disparity</span>
                    <span className="font-mono font-bold text-indigo-300 text-sm">{fairness.demographic_parity_difference.toFixed(4)}</span>
                  </div>
                  <div className="p-3 rounded-xl border border-white/[0.06] bg-slate-900/40 flex justify-between items-center">
                    <span className="text-slate-400">Equal Opportunity Disparity</span>
                    <span className="font-mono font-bold text-indigo-300 text-sm">{fairness.equal_opportunity_difference.toFixed(4)}</span>
                  </div>
                </div>
              </div>
            ) : (
              <p className="text-sm text-slate-500 py-2">Fairness metrics loading…</p>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: USER MANAGEMENT */}
      {activeTab === 'users' && (
        <div className="space-y-4">
          <div className="card p-4 flex flex-col sm:flex-row gap-3 items-stretch sm:items-center justify-between">
            <div className="relative flex-1 max-w-sm">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
              <input
                type="text"
                placeholder="Search users by name or email…"
                value={userSearch}
                onChange={(e) => { setUserSearch(e.target.value); setUserPage(0); }}
                className="input-field pl-9 py-2 text-xs"
              />
            </div>
            <select
              value={userRoleFilter}
              onChange={(e) => { setUserRoleFilter(e.target.value); setUserPage(0); }}
              className="input-field py-2 px-3 text-xs w-auto bg-slate-900"
            >
              <option value="">All Roles</option>
              <option value="APPLICANT">Applicant</option>
              <option value="INSTITUTION">Institution</option>
              <option value="ADMIN">Admin</option>
            </select>
          </div>

          <div className="card overflow-hidden">
            {lUsers ? (
              <div className="p-8 text-center text-slate-400"><Spinner size={16} /> Loading users…</div>
            ) : !usersData?.items || usersData.items.length === 0 ? (
              <div className="p-12 text-center text-slate-400">No users found.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                    <tr>
                      <th className="px-4 py-3 font-semibold">User</th>
                      <th className="px-4 py-3 font-semibold">Role</th>
                      <th className="px-4 py-3 font-semibold">Institution</th>
                      <th className="px-4 py-3 font-semibold">Account Status</th>
                      <th className="px-4 py-3 font-semibold">Created</th>
                      <th className="px-4 py-3 font-semibold text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {usersData.items.map((u) => {
                      const isSelf = currentUser?.id === u.id;
                      return (
                        <tr key={u.id} className="hover:bg-white/[0.02]">
                          <td className="px-4 py-3">
                            <div className="font-semibold text-slate-200">{u.name} {isSelf && <span className="text-[10px] text-indigo-400 font-mono">(You)</span>}</div>
                            <div className="text-slate-400 text-[11px] font-mono">{u.email}</div>
                          </td>
                          <td className="px-4 py-3">
                            <select
                              value={u.role}
                              disabled={isSelf || userRoleMutation.isPending}
                              onChange={(e) => userRoleMutation.mutate({ uid: u.id, role: e.target.value as Role })}
                              className="bg-slate-800 text-slate-200 rounded px-2 py-1 border border-white/[0.08] text-xs font-semibold focus:outline-none"
                            >
                              <option value="APPLICANT">APPLICANT</option>
                              <option value="INSTITUTION">INSTITUTION</option>
                              <option value="ADMIN">ADMIN</option>
                            </select>
                          </td>
                          <td className="px-4 py-3 text-slate-300">
                            {u.institution_name || '—'}
                          </td>
                          <td className="px-4 py-3">
                            <span className={`px-2 py-0.5 rounded text-[10px] font-bold border ${
                              u.is_active
                                ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/20'
                                : 'bg-rose-500/10 text-rose-300 border-rose-500/20'
                            }`}>
                              {u.is_active ? 'ACTIVE' : 'DEACTIVATED'}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-slate-500">
                            {u.created_at ? new Date(u.created_at).toLocaleDateString() : '—'}
                          </td>
                          <td className="px-4 py-3 text-right">
                            <button
                              disabled={isSelf || userStatusMutation.isPending}
                              onClick={() => userStatusMutation.mutate({ uid: u.id, is_active: !u.is_active })}
                              className={`px-2.5 py-1 rounded text-xs font-semibold border transition-colors ${
                                u.is_active
                                  ? 'bg-rose-500/10 text-rose-300 border-rose-500/20 hover:bg-rose-500/20'
                                  : 'bg-emerald-500/10 text-emerald-300 border-emerald-500/20 hover:bg-emerald-500/20'
                              } disabled:opacity-30`}
                            >
                              {u.is_active ? 'Deactivate' : 'Activate'}
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Model Retraining History */}
          <div className="card overflow-hidden">
            <div className="px-4 py-3 border-b border-white/[0.06] flex items-center justify-between">
              <h3 className="font-semibold text-white text-sm">Model Retraining Logs (Persisted)</h3>
              <span className="text-xs text-slate-400">{trainingLogs?.length ?? 0} runs</span>
            </div>
            {lTrainLogs ? (
              <div className="p-6 text-center text-slate-400"><Spinner size={16} /> Loading retraining logs…</div>
            ) : !trainingLogs || trainingLogs.length === 0 ? (
              <div className="p-8 text-center text-slate-400 text-xs">No persisted retraining runs found.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                    <tr>
                      <th className="px-4 py-2.5 font-semibold">Timestamp</th>
                      <th className="px-4 py-2.5 font-semibold">Run ID</th>
                      <th className="px-4 py-2.5 font-semibold">Model</th>
                      <th className="px-4 py-2.5 font-semibold">Status</th>
                      <th className="px-4 py-2.5 font-semibold">Dataset</th>
                      <th className="px-4 py-2.5 font-semibold">PR-AUC / ROC-AUC</th>
                      <th className="px-4 py-2.5 font-semibold">Error</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {trainingLogs.map((run) => {
                      const m = (run.metrics || {}) as Record<string, number>;
                      return (
                        <tr key={run.training_run_id} className="hover:bg-white/[0.02]">
                          <td className="px-4 py-2.5 text-slate-400 whitespace-nowrap">
                            {run.training_started_at ? new Date(run.training_started_at).toLocaleString() : '—'}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[11px] text-slate-300">{run.training_run_id}</td>
                          <td className="px-4 py-2.5 font-mono text-indigo-300">{run.model_version}</td>
                          <td className="px-4 py-2.5">
                            <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${run.training_status === 'succeeded' ? 'bg-emerald-500/10 text-emerald-300' : 'bg-rose-500/10 text-rose-300'}`}>
                              {run.training_status}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 text-slate-400">{run.dataset_version || '—'}</td>
                          <td className="px-4 py-2.5 font-mono text-slate-200">
                            {typeof m.pr_auc === 'number' ? m.pr_auc.toFixed(4) : '—'} / {typeof m.roc_auc === 'number' ? m.roc_auc.toFixed(4) : '—'}
                          </td>
                          <td className="px-4 py-2.5 text-rose-400 max-w-xs truncate">{run.error_summary || '—'}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Federated Learning History */}
          <div className="card overflow-hidden">
            <div className="px-4 py-3 border-b border-white/[0.06] flex items-center justify-between">
              <h3 className="font-semibold text-white text-sm">Federated Learning Logs (Persisted)</h3>
              <span className="text-xs text-slate-400">{federatedLogs?.length ?? 0} rounds</span>
            </div>
            {lFedLogs ? (
              <div className="p-6 text-center text-slate-400"><Spinner size={16} /> Loading federated logs…</div>
            ) : !federatedLogs || federatedLogs.length === 0 ? (
              <div className="p-8 text-center text-slate-400 text-xs">No persisted federated learning rounds found.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                    <tr>
                      <th className="px-4 py-2.5 font-semibold">Timestamp</th>
                      <th className="px-4 py-2.5 font-semibold">Run ID</th>
                      <th className="px-4 py-2.5 font-semibold">Round</th>
                      <th className="px-4 py-2.5 font-semibold">Status</th>
                      <th className="px-4 py-2.5 font-semibold">Model Version</th>
                      <th className="px-4 py-2.5 font-semibold">Clients</th>
                      <th className="px-4 py-2.5 font-semibold">PR-AUC / ROC-AUC</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {federatedLogs.map((r) => {
                      const gm = ((r.metrics || {}).global_metrics || {}) as Record<string, number>;
                      return (
                        <tr key={r.id} className="hover:bg-white/[0.02]">
                          <td className="px-4 py-2.5 text-slate-400 whitespace-nowrap">
                            {r.created_at ? new Date(r.created_at).toLocaleString() : '—'}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[11px] text-slate-300">{r.run_id}</td>
                          <td className="px-4 py-2.5 font-mono text-slate-200">#{r.round_number}</td>
                          <td className="px-4 py-2.5">
                            <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-indigo-500/10 text-indigo-300">
                              {r.status}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 font-mono text-indigo-300">{r.global_model_version}</td>
                          <td className="px-4 py-2.5 text-slate-300">{(r.participating_clients || []).join(', ') || '—'}</td>
                          <td className="px-4 py-2.5 font-mono text-slate-200">
                            {typeof gm.pr_auc === 'number' ? gm.pr_auc.toFixed(4) : '—'} / {typeof gm.roc_auc === 'number' ? gm.roc_auc.toFixed(4) : '—'}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: INSTITUTION GOVERNANCE */}
      {activeTab === 'institutions' && (
        <div className="space-y-4">
          <div className="flex justify-between items-center">
            <div>
              <h3 className="text-white font-semibold text-sm">Financial Institution Partners</h3>
              <p className="text-xs text-slate-400">Review registrations, activate nodes, or suspend access</p>
            </div>
            <button
              onClick={() => setShowAddInstModal(true)}
              className="btn-primary py-2 px-4 text-xs font-semibold flex items-center gap-1.5"
            >
              + Register Institution
            </button>
          </div>

          <div className="card overflow-hidden">
            {lInsts ? (
              <div className="p-8 text-center text-slate-400"><Spinner size={16} /> Loading institutions…</div>
            ) : !institutions || institutions.length === 0 ? (
              <div className="p-12 text-center text-slate-400">No institutions registered.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                    <tr>
                      <th className="px-4 py-3 font-semibold">Institution</th>
                      <th className="px-4 py-3 font-semibold">Type</th>
                      <th className="px-4 py-3 font-semibold">Status</th>
                      <th className="px-4 py-3 font-semibold">Active Users</th>
                      <th className="px-4 py-3 font-semibold">Reviewer & Notes</th>
                      <th className="px-4 py-3 font-semibold text-right">Review Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {institutions.map((inst) => (
                      <tr key={inst.id} className="hover:bg-white/[0.02]">
                        <td className="px-4 py-3">
                          <span className="font-bold text-slate-200 block text-sm">{inst.name}</span>
                          <span className="font-mono text-[10px] text-slate-500">ID #{inst.id}</span>
                        </td>
                        <td className="px-4 py-3 text-slate-300">{inst.type}</td>
                        <td className="px-4 py-3">
                          <span className={`px-2 py-0.5 rounded text-[10px] font-bold border ${
                            inst.status === 'ACTIVE'
                              ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/20'
                              : inst.status === 'PENDING'
                              ? 'bg-amber-500/10 text-amber-300 border-amber-500/20'
                              : 'bg-rose-500/10 text-rose-300 border-rose-500/20'
                          }`}>
                            {inst.status}
                          </span>
                        </td>
                        <td className="px-4 py-3 font-mono text-slate-200">{inst.user_count}</td>
                        <td className="px-4 py-3 text-slate-400 max-w-xs truncate">
                          {inst.reviewer_name ? (
                            <div>
                              <span className="text-slate-300">{inst.reviewer_name}: </span>
                              <span className="italic">{inst.review_notes || 'Approved'}</span>
                              <span className="block text-[10px] text-slate-500">
                                {inst.reviewed_at ? new Date(inst.reviewed_at).toLocaleDateString() : ''}
                              </span>
                            </div>
                          ) : '—'}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <button
                            onClick={() => { setSelectedInstForReview(inst.id); setInstReviewStatus(inst.status); setInstReviewNotes(inst.review_notes || ''); }}
                            className="px-3 py-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 border border-white/[0.08] text-xs font-semibold"
                          >
                            Update Status
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Model Retraining History */}
          <div className="card overflow-hidden">
            <div className="px-4 py-3 border-b border-white/[0.06] flex items-center justify-between">
              <h3 className="font-semibold text-white text-sm">Model Retraining Logs (Persisted)</h3>
              <span className="text-xs text-slate-400">{trainingLogs?.length ?? 0} runs</span>
            </div>
            {lTrainLogs ? (
              <div className="p-6 text-center text-slate-400"><Spinner size={16} /> Loading retraining logs…</div>
            ) : !trainingLogs || trainingLogs.length === 0 ? (
              <div className="p-8 text-center text-slate-400 text-xs">No persisted retraining runs found.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                    <tr>
                      <th className="px-4 py-2.5 font-semibold">Timestamp</th>
                      <th className="px-4 py-2.5 font-semibold">Run ID</th>
                      <th className="px-4 py-2.5 font-semibold">Model</th>
                      <th className="px-4 py-2.5 font-semibold">Status</th>
                      <th className="px-4 py-2.5 font-semibold">Dataset</th>
                      <th className="px-4 py-2.5 font-semibold">PR-AUC / ROC-AUC</th>
                      <th className="px-4 py-2.5 font-semibold">Error</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {trainingLogs.map((run) => {
                      const m = (run.metrics || {}) as Record<string, number>;
                      return (
                        <tr key={run.training_run_id} className="hover:bg-white/[0.02]">
                          <td className="px-4 py-2.5 text-slate-400 whitespace-nowrap">
                            {run.training_started_at ? new Date(run.training_started_at).toLocaleString() : '—'}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[11px] text-slate-300">{run.training_run_id}</td>
                          <td className="px-4 py-2.5 font-mono text-indigo-300">{run.model_version}</td>
                          <td className="px-4 py-2.5">
                            <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${run.training_status === 'succeeded' ? 'bg-emerald-500/10 text-emerald-300' : 'bg-rose-500/10 text-rose-300'}`}>
                              {run.training_status}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 text-slate-400">{run.dataset_version || '—'}</td>
                          <td className="px-4 py-2.5 font-mono text-slate-200">
                            {typeof m.pr_auc === 'number' ? m.pr_auc.toFixed(4) : '—'} / {typeof m.roc_auc === 'number' ? m.roc_auc.toFixed(4) : '—'}
                          </td>
                          <td className="px-4 py-2.5 text-rose-400 max-w-xs truncate">{run.error_summary || '—'}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Federated Learning History */}
          <div className="card overflow-hidden">
            <div className="px-4 py-3 border-b border-white/[0.06] flex items-center justify-between">
              <h3 className="font-semibold text-white text-sm">Federated Learning Logs (Persisted)</h3>
              <span className="text-xs text-slate-400">{federatedLogs?.length ?? 0} rounds</span>
            </div>
            {lFedLogs ? (
              <div className="p-6 text-center text-slate-400"><Spinner size={16} /> Loading federated logs…</div>
            ) : !federatedLogs || federatedLogs.length === 0 ? (
              <div className="p-8 text-center text-slate-400 text-xs">No persisted federated learning rounds found.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                    <tr>
                      <th className="px-4 py-2.5 font-semibold">Timestamp</th>
                      <th className="px-4 py-2.5 font-semibold">Run ID</th>
                      <th className="px-4 py-2.5 font-semibold">Round</th>
                      <th className="px-4 py-2.5 font-semibold">Status</th>
                      <th className="px-4 py-2.5 font-semibold">Model Version</th>
                      <th className="px-4 py-2.5 font-semibold">Clients</th>
                      <th className="px-4 py-2.5 font-semibold">PR-AUC / ROC-AUC</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {federatedLogs.map((r) => {
                      const gm = ((r.metrics || {}).global_metrics || {}) as Record<string, number>;
                      return (
                        <tr key={r.id} className="hover:bg-white/[0.02]">
                          <td className="px-4 py-2.5 text-slate-400 whitespace-nowrap">
                            {r.created_at ? new Date(r.created_at).toLocaleString() : '—'}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[11px] text-slate-300">{r.run_id}</td>
                          <td className="px-4 py-2.5 font-mono text-slate-200">#{r.round_number}</td>
                          <td className="px-4 py-2.5">
                            <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-indigo-500/10 text-indigo-300">
                              {r.status}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 font-mono text-indigo-300">{r.global_model_version}</td>
                          <td className="px-4 py-2.5 text-slate-300">{(r.participating_clients || []).join(', ') || '—'}</td>
                          <td className="px-4 py-2.5 font-mono text-slate-200">
                            {typeof gm.pr_auc === 'number' ? gm.pr_auc.toFixed(4) : '—'} / {typeof gm.roc_auc === 'number' ? gm.roc_auc.toFixed(4) : '—'}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 4: MODEL REGISTRY & RETRAINING (Section 4.1 compliant) */}
      {activeTab === 'models' && (
        <div className="space-y-6">
          {/* Live Federated Network Visualizer */}
          <FederatedNetworkVisualizer
            onTrainingComplete={() => {
              qc.invalidateQueries({ queryKey: ['admin-model-metrics'] });
              qc.invalidateQueries({ queryKey: ['admin-fed-rounds'] });
            }}
          />

          {/* Federated Averaging Orchestration Panel */}
          <div className="card p-6 space-y-6">
            <div className="flex items-center justify-between border-b border-white/[0.06] pb-4">
              <div className="flex items-center gap-3">
                <div className="w-9 h-9 rounded-xl bg-emerald-600/20 text-emerald-400 flex items-center justify-center border border-emerald-500/30">
                  <Activity size={18} />
                </div>
                <div>
                  <h2 className="font-bold text-white text-lg">Federated Averaging Orchestrator</h2>
                  <p className="text-xs text-slate-400">Trigger multi-party FedAvg across Bank A, Bank B, and FinTech C</p>
                </div>
              </div>
            </div>

            <div className="flex flex-col sm:flex-row items-stretch sm:items-end gap-4 bg-slate-900/40 p-4 rounded-xl border border-white/[0.06]">
              <div className="space-y-1 sm:w-48">
                <label className="label text-xs">Federated Rounds</label>
                <input
                  type="number"
                  min={1}
                  max={20}
                  className="input-field font-mono py-2 text-sm"
                  value={rounds}
                  onChange={e => setRounds(parseInt(e.target.value) || 1)}
                />
              </div>
              <button
                onClick={() => fedTrainMutation.mutate()}
                disabled={fedTrainMutation.isPending}
                className="btn-primary py-2.5 px-6 text-sm font-semibold flex items-center justify-center gap-2 sm:self-end"
              >
                {fedTrainMutation.isPending ? (
                  <><Spinner size={16} /> Executing FedAvg Aggregation…</>
                ) : (
                  <><Play size={16} /> Start Federated Training</>
                )}
              </button>
            </div>

            {fedTrainMutation.isError && <ErrorMessage message="Federated training run failed. Check server logs." />}

            {fedTrainMutation.isSuccess && (
              <div className="rounded-xl bg-emerald-500/10 border border-emerald-500/20 p-4 text-sm text-emerald-300 flex items-center gap-3">
                <CheckCircle2 size={18} className="shrink-0" />
                <span className="leading-relaxed">
                  Federated training completed successfully! New Global Model: <strong className="font-mono text-white">{fedTrainMutation.data.global_model_version}</strong> (ROC-AUC: <strong className="font-mono text-white">{fedTrainMutation.data.final_global_metrics?.roc_auc?.toFixed(4)}</strong>)
                </span>
              </div>
            )}

            {/* Federated Rounds Execution History */}
            {fedRounds && fedRounds.length > 0 && (
              <div className="pt-2">
                <div className="flex items-center gap-2 mb-3">
                  <History size={14} className="text-slate-400" />
                  <h3 className="text-xs font-semibold text-slate-400 uppercase tracking-wider">Orchestration Execution Log</h3>
                </div>
                <div className="overflow-x-auto rounded-xl border border-white/[0.06]">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                      <tr>
                        <th className="px-4 py-3 font-semibold">Round</th>
                        <th className="px-4 py-3 font-semibold">Status</th>
                        <th className="px-4 py-3 font-semibold">Model Version</th>
                        <th className="px-4 py-3 font-semibold">Nodes</th>
                        <th className="px-4 py-3 font-semibold text-right">Timestamp</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-white/[0.04]">
                      {fedRounds.slice(0, 5).map(r => (
                        <tr key={r.id ?? r.round_number} className="hover:bg-white/[0.02]">
                          <td className="px-4 py-2.5 font-bold font-mono text-slate-200">Round {r.round_number}</td>
                          <td className="px-4 py-2.5">
                            <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-500/10 text-emerald-300 border border-emerald-500/20">
                              {r.status}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 font-mono text-indigo-300">{r.global_model_version}</td>
                          <td className="px-4 py-2.5 text-slate-400 truncate max-w-[200px]">{r.participating_clients}</td>
                          <td className="px-4 py-2.5 text-slate-500 text-right">{new Date(r.created_at).toLocaleString()}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>

          {/* Model Retraining History */}
          <div className="card overflow-hidden">
            <div className="px-4 py-3 border-b border-white/[0.06] flex items-center justify-between">
              <h3 className="font-semibold text-white text-sm">Model Retraining Logs (Persisted)</h3>
              <span className="text-xs text-slate-400">{trainingLogs?.length ?? 0} runs</span>
            </div>
            {lTrainLogs ? (
              <div className="p-6 text-center text-slate-400"><Spinner size={16} /> Loading retraining logs…</div>
            ) : !trainingLogs || trainingLogs.length === 0 ? (
              <div className="p-8 text-center text-slate-400 text-xs">No persisted retraining runs found.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                    <tr>
                      <th className="px-4 py-2.5 font-semibold">Timestamp</th>
                      <th className="px-4 py-2.5 font-semibold">Run ID</th>
                      <th className="px-4 py-2.5 font-semibold">Model</th>
                      <th className="px-4 py-2.5 font-semibold">Status</th>
                      <th className="px-4 py-2.5 font-semibold">Dataset</th>
                      <th className="px-4 py-2.5 font-semibold">PR-AUC / ROC-AUC</th>
                      <th className="px-4 py-2.5 font-semibold">Error</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {trainingLogs.map((run) => {
                      const m = (run.metrics || {}) as Record<string, number>;
                      return (
                        <tr key={run.training_run_id} className="hover:bg-white/[0.02]">
                          <td className="px-4 py-2.5 text-slate-400 whitespace-nowrap">
                            {run.training_started_at ? new Date(run.training_started_at).toLocaleString() : '—'}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[11px] text-slate-300">{run.training_run_id}</td>
                          <td className="px-4 py-2.5 font-mono text-indigo-300">{run.model_version}</td>
                          <td className="px-4 py-2.5">
                            <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${run.training_status === 'succeeded' ? 'bg-emerald-500/10 text-emerald-300' : 'bg-rose-500/10 text-rose-300'}`}>
                              {run.training_status}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 text-slate-400">{run.dataset_version || '—'}</td>
                          <td className="px-4 py-2.5 font-mono text-slate-200">
                            {typeof m.pr_auc === 'number' ? m.pr_auc.toFixed(4) : '—'} / {typeof m.roc_auc === 'number' ? m.roc_auc.toFixed(4) : '—'}
                          </td>
                          <td className="px-4 py-2.5 text-rose-400 max-w-xs truncate">{run.error_summary || '—'}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Federated Learning History */}
          <div className="card overflow-hidden">
            <div className="px-4 py-3 border-b border-white/[0.06] flex items-center justify-between">
              <h3 className="font-semibold text-white text-sm">Federated Learning Logs (Persisted)</h3>
              <span className="text-xs text-slate-400">{federatedLogs?.length ?? 0} rounds</span>
            </div>
            {lFedLogs ? (
              <div className="p-6 text-center text-slate-400"><Spinner size={16} /> Loading federated logs…</div>
            ) : !federatedLogs || federatedLogs.length === 0 ? (
              <div className="p-8 text-center text-slate-400 text-xs">No persisted federated learning rounds found.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                    <tr>
                      <th className="px-4 py-2.5 font-semibold">Timestamp</th>
                      <th className="px-4 py-2.5 font-semibold">Run ID</th>
                      <th className="px-4 py-2.5 font-semibold">Round</th>
                      <th className="px-4 py-2.5 font-semibold">Status</th>
                      <th className="px-4 py-2.5 font-semibold">Model Version</th>
                      <th className="px-4 py-2.5 font-semibold">Clients</th>
                      <th className="px-4 py-2.5 font-semibold">PR-AUC / ROC-AUC</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {federatedLogs.map((r) => {
                      const gm = ((r.metrics || {}).global_metrics || {}) as Record<string, number>;
                      return (
                        <tr key={r.id} className="hover:bg-white/[0.02]">
                          <td className="px-4 py-2.5 text-slate-400 whitespace-nowrap">
                            {r.created_at ? new Date(r.created_at).toLocaleString() : '—'}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[11px] text-slate-300">{r.run_id}</td>
                          <td className="px-4 py-2.5 font-mono text-slate-200">#{r.round_number}</td>
                          <td className="px-4 py-2.5">
                            <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-indigo-500/10 text-indigo-300">
                              {r.status}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 font-mono text-indigo-300">{r.global_model_version}</td>
                          <td className="px-4 py-2.5 text-slate-300">{(r.participating_clients || []).join(', ') || '—'}</td>
                          <td className="px-4 py-2.5 font-mono text-slate-200">
                            {typeof gm.pr_auc === 'number' ? gm.pr_auc.toFixed(4) : '—'} / {typeof gm.roc_auc === 'number' ? gm.roc_auc.toFixed(4) : '—'}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 5: AUDIT LOGS */}
      {activeTab === 'audit' && (
        <div className="space-y-4">
          <div className="card p-4 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <FileText size={16} className="text-indigo-400" />
              <h3 className="font-semibold text-white text-sm">Platform Security & Governance Audit Trail</h3>
            </div>
            <select
              value={auditActionFilter}
              onChange={(e) => setAuditActionFilter(e.target.value)}
              className="input-field py-1.5 px-3 text-xs w-auto bg-slate-900"
            >
              <option value="">All Actions</option>
              <option value="USER_ROLE_CHANGED">User Role Changed</option>
              <option value="USER_STATUS_CHANGED">User Status Changed</option>
              <option value="INSTITUTION_REGISTERED">Institution Registered</option>
              <option value="INSTITUTION_STATUS_CHANGED">Institution Status Changed</option>
              <option value="INSTITUTION_DECISION_SUBMITTED">Decision Submitted</option>
              <option value="MODEL_RETRAINED">Model Retrained</option>
            </select>
          </div>

          <div className="card overflow-hidden">
            {lAudit ? (
              <div className="p-8 text-center text-slate-400"><Spinner size={16} /> Loading audit records…</div>
            ) : !auditLogs?.items || auditLogs.items.length === 0 ? (
              <div className="p-12 text-center text-slate-400">No audit records found.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                    <tr>
                      <th className="px-4 py-3 font-semibold">Timestamp</th>
                      <th className="px-4 py-3 font-semibold">Actor</th>
                      <th className="px-4 py-3 font-semibold">Action</th>
                      <th className="px-4 py-3 font-semibold">Target</th>
                      <th className="px-4 py-3 font-semibold">Details</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {auditLogs.items.map((log) => (
                      <tr key={log.id} className="hover:bg-white/[0.02]">
                        <td className="px-4 py-3 text-slate-500 whitespace-nowrap">
                          {log.created_at ? new Date(log.created_at).toLocaleString() : '—'}
                        </td>
                        <td className="px-4 py-3 text-slate-200 font-mono text-[11px]">
                          {log.actor_email || `User #${log.actor_id || 'System'}`}
                        </td>
                        <td className="px-4 py-3">
                          <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-indigo-500/10 text-indigo-300 border border-indigo-500/20">
                            {log.action}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-slate-300">
                          <span className="font-medium capitalize">{log.target_type}</span>
                          {log.target_id && <span className="font-mono text-slate-500 ml-1">#{log.target_id}</span>}
                        </td>
                        <td className="px-4 py-3 font-mono text-[10px] text-slate-400 max-w-xs truncate">
                          {log.details ? JSON.stringify(log.details) : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Model Retraining History */}
          <div className="card overflow-hidden">
            <div className="px-4 py-3 border-b border-white/[0.06] flex items-center justify-between">
              <h3 className="font-semibold text-white text-sm">Model Retraining Logs (Persisted)</h3>
              <span className="text-xs text-slate-400">{trainingLogs?.length ?? 0} runs</span>
            </div>
            {lTrainLogs ? (
              <div className="p-6 text-center text-slate-400"><Spinner size={16} /> Loading retraining logs…</div>
            ) : !trainingLogs || trainingLogs.length === 0 ? (
              <div className="p-8 text-center text-slate-400 text-xs">No persisted retraining runs found.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                    <tr>
                      <th className="px-4 py-2.5 font-semibold">Timestamp</th>
                      <th className="px-4 py-2.5 font-semibold">Run ID</th>
                      <th className="px-4 py-2.5 font-semibold">Model</th>
                      <th className="px-4 py-2.5 font-semibold">Status</th>
                      <th className="px-4 py-2.5 font-semibold">Dataset</th>
                      <th className="px-4 py-2.5 font-semibold">PR-AUC / ROC-AUC</th>
                      <th className="px-4 py-2.5 font-semibold">Error</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {trainingLogs.map((run) => {
                      const m = (run.metrics || {}) as Record<string, number>;
                      return (
                        <tr key={run.training_run_id} className="hover:bg-white/[0.02]">
                          <td className="px-4 py-2.5 text-slate-400 whitespace-nowrap">
                            {run.training_started_at ? new Date(run.training_started_at).toLocaleString() : '—'}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[11px] text-slate-300">{run.training_run_id}</td>
                          <td className="px-4 py-2.5 font-mono text-indigo-300">{run.model_version}</td>
                          <td className="px-4 py-2.5">
                            <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${run.training_status === 'succeeded' ? 'bg-emerald-500/10 text-emerald-300' : 'bg-rose-500/10 text-rose-300'}`}>
                              {run.training_status}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 text-slate-400">{run.dataset_version || '—'}</td>
                          <td className="px-4 py-2.5 font-mono text-slate-200">
                            {typeof m.pr_auc === 'number' ? m.pr_auc.toFixed(4) : '—'} / {typeof m.roc_auc === 'number' ? m.roc_auc.toFixed(4) : '—'}
                          </td>
                          <td className="px-4 py-2.5 text-rose-400 max-w-xs truncate">{run.error_summary || '—'}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Federated Learning History */}
          <div className="card overflow-hidden">
            <div className="px-4 py-3 border-b border-white/[0.06] flex items-center justify-between">
              <h3 className="font-semibold text-white text-sm">Federated Learning Logs (Persisted)</h3>
              <span className="text-xs text-slate-400">{federatedLogs?.length ?? 0} rounds</span>
            </div>
            {lFedLogs ? (
              <div className="p-6 text-center text-slate-400"><Spinner size={16} /> Loading federated logs…</div>
            ) : !federatedLogs || federatedLogs.length === 0 ? (
              <div className="p-8 text-center text-slate-400 text-xs">No persisted federated learning rounds found.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                    <tr>
                      <th className="px-4 py-2.5 font-semibold">Timestamp</th>
                      <th className="px-4 py-2.5 font-semibold">Run ID</th>
                      <th className="px-4 py-2.5 font-semibold">Round</th>
                      <th className="px-4 py-2.5 font-semibold">Status</th>
                      <th className="px-4 py-2.5 font-semibold">Model Version</th>
                      <th className="px-4 py-2.5 font-semibold">Clients</th>
                      <th className="px-4 py-2.5 font-semibold">PR-AUC / ROC-AUC</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {federatedLogs.map((r) => {
                      const gm = ((r.metrics || {}).global_metrics || {}) as Record<string, number>;
                      return (
                        <tr key={r.id} className="hover:bg-white/[0.02]">
                          <td className="px-4 py-2.5 text-slate-400 whitespace-nowrap">
                            {r.created_at ? new Date(r.created_at).toLocaleString() : '—'}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[11px] text-slate-300">{r.run_id}</td>
                          <td className="px-4 py-2.5 font-mono text-slate-200">#{r.round_number}</td>
                          <td className="px-4 py-2.5">
                            <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-indigo-500/10 text-indigo-300">
                              {r.status}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 font-mono text-indigo-300">{r.global_model_version}</td>
                          <td className="px-4 py-2.5 text-slate-300">{(r.participating_clients || []).join(', ') || '—'}</td>
                          <td className="px-4 py-2.5 font-mono text-slate-200">
                            {typeof gm.pr_auc === 'number' ? gm.pr_auc.toFixed(4) : '—'} / {typeof gm.roc_auc === 'number' ? gm.roc_auc.toFixed(4) : '—'}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 6: SYSTEM HEALTH */}
      {activeTab === 'health' && (
        <div className="card p-6 space-y-5">
          <div className="flex items-center justify-between border-b border-white/[0.06] pb-4">
            <div className="flex items-center gap-3">
              <HeartPulse size={20} className={health?.overall === 'healthy' ? 'text-emerald-400' : 'text-amber-400'} />
              <div>
                <h3 className="font-bold text-white text-base">Platform Component Health Check</h3>
                <p className="text-xs text-slate-400">Real-time status of dependencies, ML storage, and federated partitions</p>
              </div>
            </div>
            <span className={`px-3 py-1 rounded-full text-xs font-bold border ${
              health?.overall === 'healthy'
                ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/20'
                : 'bg-amber-500/10 text-amber-300 border-amber-500/20'
            }`}>
              {health?.overall ? health.overall.toUpperCase() : 'CHECKING…'}
            </span>
          </div>

          {lHealth ? (
            <div className="p-8 text-center text-slate-400"><Spinner size={16} /> Running health diagnostics…</div>
          ) : health?.checks ? (
            <div className="grid sm:grid-cols-2 gap-4">
              {Object.entries(health.checks).map(([comp, st]) => (
                <div key={comp} className="p-4 rounded-xl border border-white/[0.06] bg-slate-900/40 flex items-center justify-between">
                  <div>
                    <span className="text-xs font-semibold text-slate-200 capitalize block">
                      {comp.replace(/_/g, ' ')}
                    </span>
                    <span className="text-[10px] text-slate-500">Core component</span>
                  </div>
                  <span className={`px-2.5 py-0.5 rounded text-[11px] font-bold border font-mono ${
                    st === 'ok'
                      ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/20'
                      : 'bg-rose-500/10 text-rose-300 border-rose-500/20'
                  }`}>
                    {st}
                  </span>
                </div>
              ))}
            </div>
          ) : null}
        </div>
      )}

      {/* MODAL: Register Institution */}
      {showAddInstModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm animate-fade-in">
          <div className="bg-slate-900 border border-white/[0.1] rounded-2xl max-w-md w-full p-6 space-y-4 shadow-2xl">
            <div className="flex justify-between items-center border-b border-white/[0.08] pb-3">
              <h3 className="font-bold text-white text-base">Register Financial Institution</h3>
              <button onClick={() => setShowAddInstModal(false)} className="text-slate-400 hover:text-white">✕</button>
            </div>
            <div className="space-y-3">
              <div>
                <label className="label text-xs">Institution Name</label>
                <input
                  type="text"
                  placeholder="e.g. NeoBank Global"
                  value={newInstName}
                  onChange={(e) => setNewInstName(e.target.value)}
                  className="input-field text-xs py-2"
                />
              </div>
              <div>
                <label className="label text-xs">Institution Type</label>
                <select
                  value={newInstType}
                  onChange={(e) => setNewInstType(e.target.value)}
                  className="input-field text-xs py-2 bg-slate-900"
                >
                  <option value="Bank">Bank</option>
                  <option value="NBFC">NBFC</option>
                  <option value="FinTech">FinTech</option>
                  <option value="Credit Union">Credit Union</option>
                </select>
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2 border-t border-white/[0.08]">
              <button onClick={() => setShowAddInstModal(false)} className="px-4 py-2 text-xs rounded bg-slate-800 text-slate-300">
                Cancel
              </button>
              <button
                onClick={() => createInstMutation.mutate()}
                disabled={!newInstName.trim() || createInstMutation.isPending}
                className="btn-primary py-2 px-4 text-xs font-semibold"
              >
                {createInstMutation.isPending ? 'Registering…' : 'Register'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Institution Status Review */}
      {selectedInstForReview !== null && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm animate-fade-in">
          <div className="bg-slate-900 border border-white/[0.1] rounded-2xl max-w-md w-full p-6 space-y-4 shadow-2xl">
            <div className="flex justify-between items-center border-b border-white/[0.08] pb-3">
              <h3 className="font-bold text-white text-base">Review Institution Status</h3>
              <button onClick={() => setSelectedInstForReview(null)} className="text-slate-400 hover:text-white">✕</button>
            </div>
            <div className="space-y-3">
              <div>
                <label className="label text-xs">Approval / Review Decision</label>
                <select
                  value={instReviewStatus}
                  onChange={(e) => setInstReviewStatus(e.target.value)}
                  className="input-field text-xs py-2 bg-slate-900"
                >
                  <option value="ACTIVE">ACTIVE (Approved)</option>
                  <option value="PENDING">PENDING (Under review)</option>
                  <option value="SUSPENDED">SUSPENDED (Temporarily locked)</option>
                  <option value="REJECTED">REJECTED (Denied)</option>
                </select>
              </div>
              <div>
                <label className="label text-xs">Reviewer Notes / Reason</label>
                <textarea
                  rows={3}
                  value={instReviewNotes}
                  onChange={(e) => setInstReviewNotes(e.target.value)}
                  placeholder="Reason for approval, suspension, or rejection…"
                  className="input-field text-xs py-2"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2 border-t border-white/[0.08]">
              <button onClick={() => setSelectedInstForReview(null)} className="px-4 py-2 text-xs rounded bg-slate-800 text-slate-300">
                Cancel
              </button>
              <button
                onClick={() => updateInstStatusMutation.mutate()}
                disabled={updateInstStatusMutation.isPending}
                className="btn-primary py-2 px-4 text-xs font-semibold"
              >
                {updateInstStatusMutation.isPending ? 'Updating…' : 'Save Review'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
