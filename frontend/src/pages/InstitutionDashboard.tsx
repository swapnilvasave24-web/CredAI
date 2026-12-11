import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Building2, Database, ShieldCheck, CheckCircle2, XCircle, HelpCircle,
  Search, Filter, ChevronLeft, ChevronRight, Eye, AlertTriangle, FileText,
  Activity, Clock, UserCheck
} from 'lucide-react';
import {
  getInstitutionStatus, getInstitutionApplications,
  getInstitutionApplication, submitInstitutionDecision, getInstitutionDecisions
} from '../services/api';
import type { ApplicationReviewItem, ApplicationDetail } from '../types';
import { StatCard, SkeletonCard, SectionHeader, Spinner, ErrorMessage } from '../components/UI';
import InstitutionTrainingPanel from '../components/InstitutionTrainingPanel';

export default function InstitutionDashboard() {
  const qc = useQueryClient();
  const [activeTab, setActiveTab] = useState<'applications' | 'decisions' | 'training'>('applications');
  const [page, setPage] = useState(0);
  const pageSize = 10;
  const [pendingOnly, setPendingOnly] = useState(false);
  const [riskFilter, setRiskFilter] = useState<string>('');
  const [searchQuery, setSearchQuery] = useState('');

  // Selected assessment for detail modal
  const [selectedAppId, setSelectedAppId] = useState<number | null>(null);
  const [decisionChoice, setDecisionChoice] = useState<'APPROVED' | 'REJECTED' | 'MORE_INFO'>('APPROVED');
  const [decisionNotes, setDecisionNotes] = useState('');
  const [decisionSuccessMsg, setDecisionSuccessMsg] = useState('');

  // Queries
  const { data: status, isLoading: lStatus } = useQuery({
    queryKey: ['inst-status'],
    queryFn: getInstitutionStatus,
  });

  const { data: appsData, isLoading: lApps } = useQuery({
    queryKey: ['inst-apps', page, pendingOnly, riskFilter, searchQuery],
    queryFn: () => getInstitutionApplications({
      skip: page * pageSize,
      limit: pageSize,
      pending_only: pendingOnly,
      risk_level: riskFilter || undefined,
      search: searchQuery || undefined,
    }),
  });

  const { data: decisions, isLoading: lDecisions } = useQuery({
    queryKey: ['inst-decisions'],
    queryFn: getInstitutionDecisions,
  });

  const { data: appDetail, isLoading: lDetail } = useQuery({
    queryKey: ['inst-app-detail', selectedAppId],
    queryFn: () => (selectedAppId ? getInstitutionApplication(selectedAppId) : null),
    enabled: selectedAppId !== null,
  });

  // Decision mutation
  const decisionMutation = useMutation({
    mutationFn: () => {
      if (!selectedAppId) throw new Error('No assessment selected');
      return submitInstitutionDecision(selectedAppId, decisionChoice, decisionNotes);
    },
    onSuccess: (data) => {
      setDecisionSuccessMsg(`Decision recorded: ${data.decision}. Status updated.`);
      qc.invalidateQueries({ queryKey: ['inst-apps'] });
      qc.invalidateQueries({ queryKey: ['inst-decisions'] });
      qc.invalidateQueries({ queryKey: ['inst-status'] });
      qc.invalidateQueries({ queryKey: ['inst-app-detail', selectedAppId] });
      setDecisionNotes('');
      setTimeout(() => setDecisionSuccessMsg(''), 4000);
    },
  });

  const totalApps = appsData?.total ?? 0;
  const totalPages = Math.ceil(totalApps / pageSize);

  const getScoreBadge = (score: number) => {
    if (score >= 740) return { bg: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20', label: 'Prime' };
    if (score >= 670) return { bg: 'bg-indigo-500/10 text-indigo-400 border-indigo-500/20', label: 'Good' };
    if (score >= 580) return { bg: 'bg-amber-500/10 text-amber-400 border-amber-500/20', label: 'Fair' };
    return { bg: 'bg-rose-500/10 text-rose-400 border-rose-500/20', label: 'High Risk' };
  };

  const getDecisionBadge = (decision?: string | null) => {
    if (!decision) return <span className="px-2 py-0.5 rounded text-[11px] font-medium bg-slate-800 text-slate-400 border border-slate-700">Pending Review</span>;
    if (decision === 'APPROVED') return <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 flex items-center gap-1 w-fit"><CheckCircle2 size={12} /> Approved</span>;
    if (decision === 'REJECTED') return <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-rose-500/15 text-rose-300 border border-rose-500/30 flex items-center gap-1 w-fit"><XCircle size={12} /> Rejected</span>;
    return <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-amber-500/15 text-amber-300 border border-amber-500/30 flex items-center gap-1 w-fit"><HelpCircle size={12} /> More Info</span>;
  };

  return (
    <div className="space-y-6">
      {/* Top Banner / Disclaimer */}
      <div className="rounded-xl bg-indigo-500/10 border border-indigo-500/20 px-4 py-3 text-xs text-indigo-300 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <ShieldCheck size={16} className="text-indigo-400 shrink-0" />
          <span>
            <strong>Demonstration Prototype:</strong> Credit assessment reviews and decisions are simulated for evaluation purposes. Not an actual loan commitment.
          </span>
        </div>
        <span className="font-mono text-indigo-200 bg-indigo-900/40 px-2 py-0.5 rounded text-[10px] uppercase tracking-wider">
          Node: {status?.client_id ?? 'bank_a'}
        </span>
      </div>

      {/* Header */}
      <SectionHeader
        title={status?.institution_name ?? 'Financial Institution Portal'}
        subtitle={`${status?.institution_type ?? 'Banking Partner'} · Assessment Review & Lending Decisions`}
      />

      {/* View Switcher */}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => setActiveTab('applications')}
          className={`px-4 py-2 rounded-xl text-xs font-semibold transition-colors ${
            activeTab === 'applications' ? 'bg-indigo-600 text-white' : 'bg-slate-900 text-slate-400 hover:text-white'
          }`}
        >
          Applications
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('decisions')}
          className={`px-4 py-2 rounded-xl text-xs font-semibold transition-colors ${
            activeTab === 'decisions' ? 'bg-indigo-600 text-white' : 'bg-slate-900 text-slate-400 hover:text-white'
          }`}
        >
          Decisions
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('training')}
          className={`px-4 py-2 rounded-xl text-xs font-semibold transition-colors ${
            activeTab === 'training' ? 'bg-indigo-600 text-white' : 'bg-slate-900 text-slate-400 hover:text-white'
          }`}
        >
          Model Training
        </button>
      </div>

      {activeTab === 'training' ? (
        <InstitutionTrainingPanel />
      ) : (
        <>

      {/* Stat Cards */}
      <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          label="Total Applications"
          value={status?.total_applications_on_platform ?? 0}
          color="blue"
          sub="Platform assessments"
        />
        <StatCard
          label="Decisions Recorded"
          value={status?.decisions_made_by_this_institution ?? 0}
          color="purple"
          sub="By your institution"
        />
      </div>

      {/* Tab Navigation */}
      <div className="flex border-b border-white/[0.06] gap-2 pt-2">
        <button
          onClick={() => setActiveTab('applications')}
          className={`px-4 py-2.5 text-sm font-semibold transition-colors border-b-2 flex items-center gap-2 ${
            activeTab === 'applications'
              ? 'border-indigo-500 text-indigo-400'
              : 'border-transparent text-slate-400 hover:text-slate-200'
          }`}
        >
          <FileText size={16} />
          Applications for Review
          {appsData?.total !== undefined && (
            <span className="text-xs px-2 py-0.2 rounded-full bg-slate-800 text-slate-300 ml-1">
              {appsData.total}
            </span>
          )}
        </button>
        <button
          onClick={() => setActiveTab('decisions')}
          className={`px-4 py-2.5 text-sm font-semibold transition-colors border-b-2 flex items-center gap-2 ${
            activeTab === 'decisions'
              ? 'border-indigo-500 text-indigo-400'
              : 'border-transparent text-slate-400 hover:text-slate-200'
          }`}
        >
          <Clock size={16} />
          Decision History
          {decisions?.length !== undefined && (
            <span className="text-xs px-2 py-0.2 rounded-full bg-slate-800 text-slate-300 ml-1">
              {decisions.length}
            </span>
          )}
        </button>
      </div>

      {/* TAB 1: Applications for Review */}
      {activeTab === 'applications' && (
        <div className="space-y-4">
          {/* Filters Bar */}
          <div className="card p-4 flex flex-col sm:flex-row gap-3 items-stretch sm:items-center justify-between">
            <div className="flex items-center gap-2 flex-1 max-w-sm">
              <div className="relative w-full">
                <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                <input
                  type="text"
                  placeholder="Search by Assessment ID…"
                  value={searchQuery}
                  onChange={(e) => { setSearchQuery(e.target.value); setPage(0); }}
                  className="input-field pl-9 py-2 text-xs"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <select
                value={riskFilter}
                onChange={(e) => { setRiskFilter(e.target.value); setPage(0); }}
                className="input-field py-2 px-3 text-xs w-auto bg-slate-900"
              >
                <option value="">All Risk Tiers</option>
                <option value="LOW_RISK">Low Risk</option>
                <option value="MEDIUM_RISK">Medium Risk</option>
                <option value="HIGH_RISK">High Risk</option>
              </select>

              <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer select-none bg-slate-900/60 px-3 py-2 rounded-lg border border-white/[0.06]">
                <input
                  type="checkbox"
                  checked={pendingOnly}
                  onChange={(e) => { setPendingOnly(e.target.checked); setPage(0); }}
                  className="rounded border-slate-700 text-indigo-600 focus:ring-indigo-500 bg-slate-800"
                />
                <span>Pending Review Only</span>
              </label>
            </div>
          </div>

          {/* Applications Table */}
          <div className="card overflow-hidden">
            {lApps ? (
              <div className="p-8 text-center text-slate-400 flex items-center justify-center gap-2">
                <Spinner size={18} /> Loading applications…
              </div>
            ) : !appsData?.items || appsData.items.length === 0 ? (
              <div className="p-12 text-center space-y-2">
                <FileText size={32} className="mx-auto text-slate-600 mb-2" />
                <p className="text-slate-300 font-semibold text-sm">No applications found</p>
                <p className="text-slate-500 text-xs">
                  {pendingOnly ? 'All available assessments have been reviewed by this institution.' : 'No assessments match the current filter criteria.'}
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                    <tr>
                      <th className="px-4 py-3 font-semibold">App ID</th>
                      <th className="px-4 py-3 font-semibold">Applicant</th>
                      <th className="px-4 py-3 font-semibold">Credit Score</th>
                      <th className="px-4 py-3 font-semibold">Default Risk</th>
                      <th className="px-4 py-3 font-semibold">Recommendation</th>
                      <th className="px-4 py-3 font-semibold">Submitted</th>
                      <th className="px-4 py-3 font-semibold">Your Decision</th>
                      <th className="px-4 py-3 font-semibold text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {appsData.items.map((app) => {
                      const badge = getScoreBadge(app.credit_score);
                      return (
                        <tr key={app.id} className="hover:bg-white/[0.02] transition-colors">
                          <td className="px-4 py-3 font-mono font-semibold text-indigo-300">
                            #{app.id}
                          </td>
                          <td className="px-4 py-3 font-medium text-slate-200">
                            {app.applicant_name}
                          </td>
                          <td className="px-4 py-3">
                            <span className={`px-2 py-0.5 rounded text-[11px] font-bold border font-mono ${badge.bg}`}>
                              {app.credit_score} / 850 ({badge.label})
                            </span>
                          </td>
                          <td className="px-4 py-3 font-mono text-slate-300">
                            {(app.default_probability * 100).toFixed(1)}%
                          </td>
                          <td className="px-4 py-3">
                            <span className={`font-semibold text-[11px] ${
                              app.recommendation === 'ELIGIBLE' ? 'text-emerald-400' :
                              app.recommendation === 'NOT_ELIGIBLE' ? 'text-rose-400' : 'text-amber-400'
                            }`}>
                              {app.recommendation.replace(/_/g, ' ')}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-slate-400">
                            {app.created_at ? new Date(app.created_at).toLocaleDateString() : '—'}
                          </td>
                          <td className="px-4 py-3">
                            {getDecisionBadge(app.institution_decision?.decision)}
                          </td>
                          <td className="px-4 py-3 text-right">
                            <button
                              onClick={() => { setSelectedAppId(app.id); setDecisionNotes(app.institution_decision?.notes || ''); }}
                              className="px-3 py-1.5 rounded-lg bg-indigo-600/20 hover:bg-indigo-600/30 text-indigo-300 border border-indigo-500/30 text-xs font-semibold inline-flex items-center gap-1.5 transition-colors"
                            >
                              <Eye size={13} />
                              Review
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {/* Pagination footer */}
            {totalPages > 1 && (
              <div className="p-3 border-t border-white/[0.06] flex items-center justify-between text-xs text-slate-400">
                <span>
                  Showing {page * pageSize + 1}–{Math.min((page + 1) * pageSize, totalApps)} of {totalApps}
                </span>
                <div className="flex items-center gap-1">
                  <button
                    disabled={page === 0}
                    onClick={() => setPage(p => p - 1)}
                    className="p-1 rounded hover:bg-slate-800 disabled:opacity-30"
                  >
                    <ChevronLeft size={16} />
                  </button>
                  <span className="px-2 font-mono text-slate-300">
                    {page + 1} / {totalPages}
                  </span>
                  <button
                    disabled={page >= totalPages - 1}
                    onClick={() => setPage(p => p + 1)}
                    className="p-1 rounded hover:bg-slate-800 disabled:opacity-30"
                  >
                    <ChevronRight size={16} />
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: Decision History */}
      {activeTab === 'decisions' && (
        <div className="card overflow-hidden">
          <div className="p-4 border-b border-white/[0.06] flex items-center justify-between">
            <h3 className="font-semibold text-white text-sm">Decisions Submitted by {status?.institution_name}</h3>
            <span className="text-xs text-slate-500">Tenant-scoped decision records</span>
          </div>
          {lDecisions ? (
            <div className="p-8 text-center text-slate-400"><Spinner size={16} /> Loading decision records…</div>
          ) : !decisions || decisions.length === 0 ? (
            <div className="p-12 text-center text-slate-400">
              <Clock size={28} className="mx-auto text-slate-600 mb-2" />
              <p className="font-semibold text-sm">No recorded decisions yet</p>
              <p className="text-xs text-slate-500 mt-1">Review applications above to submit lending decisions.</p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                  <tr>
                    <th className="px-4 py-3 font-semibold">Decision ID</th>
                    <th className="px-4 py-3 font-semibold">App ID</th>
                    <th className="px-4 py-3 font-semibold">Score</th>
                    <th className="px-4 py-3 font-semibold">Decision</th>
                    <th className="px-4 py-3 font-semibold">Reviewer Notes</th>
                    <th className="px-4 py-3 font-semibold">Reviewer</th>
                    <th className="px-4 py-3 font-semibold text-right">Timestamp</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.04]">
                  {decisions.map((d) => (
                    <tr key={d.id} className="hover:bg-white/[0.02]">
                      <td className="px-4 py-3 font-mono text-slate-400">#{d.id}</td>
                      <td className="px-4 py-3 font-mono font-semibold text-indigo-300">
                        <button onClick={() => setSelectedAppId(d.assessment_id)} className="hover:underline">
                          App #{d.assessment_id}
                        </button>
                      </td>
                      <td className="px-4 py-3 font-mono font-bold text-slate-200">
                        {d.assessment_score ? `${d.assessment_score} / 850` : '—'}
                      </td>
                      <td className="px-4 py-3">{getDecisionBadge(d.decision)}</td>
                      <td className="px-4 py-3 text-slate-300 max-w-xs truncate">{d.notes || '—'}</td>
                      <td className="px-4 py-3 text-slate-400">{d.decided_by}</td>
                      <td className="px-4 py-3 text-slate-500 text-right">
                        {new Date(d.decided_at).toLocaleString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* DETAIL MODAL: Review & Decision Workflow */}
      {selectedAppId !== null && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm animate-fade-in">
          <div className="bg-slate-900 border border-white/[0.1] rounded-2xl max-w-2xl w-full max-h-[90vh] overflow-y-auto p-6 space-y-6 shadow-2xl">
            <div className="flex items-start justify-between border-b border-white/[0.08] pb-4">
              <div>
                <span className="text-xs font-mono text-indigo-400 bg-indigo-500/10 px-2 py-0.5 rounded border border-indigo-500/20">
                  Assessment #{selectedAppId}
                </span>
                <h3 className="text-xl font-bold text-white mt-1">Application Assessment Review</h3>
                <p className="text-xs text-slate-400">
                  Privacy-preserving evaluation for applicant <strong className="text-slate-200">{appDetail?.applicant_name ?? '—'}</strong>
                </p>
              </div>
              <button
                onClick={() => setSelectedAppId(null)}
                className="text-slate-400 hover:text-white p-1 rounded-lg hover:bg-slate-800"
              >
                ✕
              </button>
            </div>

            {lDetail ? (
              <div className="p-8 text-center text-slate-400"><Spinner size={18} /> Loading assessment outputs & SHAP…</div>
            ) : appDetail ? (
              <div className="space-y-6">
                {/* Score & Risk Output */}
                <div className="grid grid-cols-3 gap-3 p-4 rounded-xl bg-slate-950/60 border border-white/[0.06]">
                  <div>
                    <span className="text-[11px] text-slate-500 uppercase font-semibold block">Credit Score</span>
                    <span className="text-2xl font-black font-mono text-indigo-300">
                      {appDetail.credit_score}
                      <span className="text-xs text-slate-500 font-normal"> / 850</span>
                    </span>
                  </div>
                  <div>
                    <span className="text-[11px] text-slate-500 uppercase font-semibold block">Default Probability</span>
                    <span className="text-2xl font-black font-mono text-slate-200">
                      {(appDetail.default_probability * 100).toFixed(1)}%
                    </span>
                  </div>
                  <div>
                    <span className="text-[11px] text-slate-500 uppercase font-semibold block">Recommendation</span>
                    <span className={`text-base font-bold mt-1 block ${
                      appDetail.recommendation === 'ELIGIBLE' ? 'text-emerald-400' :
                      appDetail.recommendation === 'NOT_ELIGIBLE' ? 'text-rose-400' : 'text-amber-400'
                    }`}>
                      {appDetail.recommendation.replace(/_/g, ' ')}
                    </span>
                  </div>
                </div>

                {/* Stored SHAP Contributors */}
                <div className="space-y-3">
                  <div className="flex items-center justify-between">
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                      Primary Model Predictors (SHAP Values)
                    </h4>
                    <span className="text-[10px] text-slate-500">From actual persisted inference</span>
                  </div>
                  <div className="space-y-2">
                    {appDetail.top_contributors?.map((c, i) => (
                      <div key={i} className="p-2.5 rounded-lg border border-white/[0.04] bg-white/[0.01] flex items-center justify-between text-xs">
                        <div className="flex items-center gap-2">
                          <span className={`w-2 h-2 rounded-full ${c.contribution_type === 'increases_risk' ? 'bg-rose-400' : 'bg-emerald-400'}`} />
                          <span className="text-slate-300 font-medium">{c.friendly_label}</span>
                          {c.is_synthetic && (
                            <span className="text-[9px] px-1 rounded bg-amber-500/10 text-amber-300 border border-amber-500/20">
                              Alt-Data
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="text-[11px] text-slate-400">
                            {c.contribution_type === 'increases_risk' ? 'Increases Default Risk' : 'Reduces Default Risk'}
                          </span>
                          <span className="font-mono text-slate-300 font-bold">
                            {c.shap_value > 0 ? `+${c.shap_value.toFixed(4)}` : c.shap_value.toFixed(4)}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Current Decision Status (if already decided) */}
                {appDetail.institution_decision && (
                  <div className="p-4 rounded-xl bg-slate-800/60 border border-white/[0.08] space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="text-xs text-slate-400 font-semibold uppercase tracking-wider">Existing Decision</span>
                      {getDecisionBadge(appDetail.institution_decision.decision)}
                    </div>
                    {appDetail.institution_decision.notes && (
                      <p className="text-xs text-slate-300 mt-1">
                        <strong>Notes:</strong> {appDetail.institution_decision.notes}
                      </p>
                    )}
                    <p className="text-[10px] text-slate-500">
                      Decided by {appDetail.institution_decision.decided_by} on {new Date(appDetail.institution_decision.decided_at).toLocaleString()}
                    </p>
                  </div>
                )}

                {/* Decision Form */}
                <div className="space-y-4 pt-2 border-t border-white/[0.06]">
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-300 flex items-center gap-1.5">
                    <UserCheck size={14} className="text-indigo-400" />
                    Record Demonstration Decision
                  </h4>

                  <div className="grid grid-cols-3 gap-2">
                    <button
                      type="button"
                      onClick={() => setDecisionChoice('APPROVED')}
                      className={`p-3 rounded-xl border text-xs font-bold transition-all flex flex-col items-center gap-1 ${
                        decisionChoice === 'APPROVED'
                          ? 'bg-emerald-500/20 border-emerald-500 text-emerald-300 shadow-lg shadow-emerald-950'
                          : 'bg-slate-900 border-white/[0.06] text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      <CheckCircle2 size={16} />
                      Approve (Demo)
                    </button>
                    <button
                      type="button"
                      onClick={() => setDecisionChoice('REJECTED')}
                      className={`p-3 rounded-xl border text-xs font-bold transition-all flex flex-col items-center gap-1 ${
                        decisionChoice === 'REJECTED'
                          ? 'bg-rose-500/20 border-rose-500 text-rose-300 shadow-lg shadow-rose-950'
                          : 'bg-slate-900 border-white/[0.06] text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      <XCircle size={16} />
                      Reject (Demo)
                    </button>
                    <button
                      type="button"
                      onClick={() => setDecisionChoice('MORE_INFO')}
                      className={`p-3 rounded-xl border text-xs font-bold transition-all flex flex-col items-center gap-1 ${
                        decisionChoice === 'MORE_INFO'
                          ? 'bg-amber-500/20 border-amber-500 text-amber-300 shadow-lg shadow-amber-950'
                          : 'bg-slate-900 border-white/[0.06] text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      <HelpCircle size={16} />
                      Request Info
                    </button>
                  </div>

                  <div>
                    <label className="label text-xs">Reviewer Notes & Justification</label>
                    <textarea
                      rows={3}
                      value={decisionNotes}
                      onChange={(e) => setDecisionNotes(e.target.value)}
                      placeholder="Add justification or required documents (e.g. verified income exceeds threshold, utility score confirms stability)…"
                      className="input-field text-xs py-2"
                    />
                  </div>

                  {decisionSuccessMsg && (
                    <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-xs text-emerald-300 flex items-center gap-2">
                      <CheckCircle2 size={14} className="shrink-0" />
                      <span>{decisionSuccessMsg}</span>
                    </div>
                  )}

                  {decisionMutation.isError && (
                    <ErrorMessage message="Failed to record decision. Please retry." />
                  )}

                  <div className="flex items-center justify-between pt-2">
                    <p className="text-[10px] text-slate-500 max-w-xs">
                      Decisions are saved permanently for this institution and audited in the platform log.
                    </p>
                    <button
                      onClick={() => decisionMutation.mutate()}
                      disabled={decisionMutation.isPending}
                      className="btn-primary py-2.5 px-6 text-xs font-semibold flex items-center gap-2"
                    >
                      {decisionMutation.isPending ? <><Spinner size={14} /> Submitting…</> : 'Save Decision'}
                    </button>
                  </div>
                </div>
              </div>
            ) : null}
          </div>
        </div>
      )}
        </>
      )}
    </div>
  );
}
