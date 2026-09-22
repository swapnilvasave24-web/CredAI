import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Play, Users, Building2, Cpu, ShieldAlert, CheckCircle2, History, Activity, Database } from 'lucide-react';
import { getAdminDashboard, getFairness, startFederatedTraining, getFederatedRounds } from '../services/api';
import { StatCard, SkeletonCard, SectionHeader, Spinner, ErrorMessage } from '../components/UI';

export default function AdminDashboard() {
  const qc = useQueryClient();
  const [rounds, setRounds] = useState(3);

  const { data: dash, isLoading: l1 } = useQuery({ queryKey: ['admin-dashboard'], queryFn: getAdminDashboard });
  const { data: fairness, isLoading: l2 } = useQuery({ queryKey: ['admin-fairness'], queryFn: getFairness });
  const { data: fedRounds } = useQuery({ queryKey: ['fed-rounds'], queryFn: getFederatedRounds });

  const trainMutation = useMutation({
    mutationFn: () => startFederatedTraining(rounds),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['admin-dashboard'] });
      qc.invalidateQueries({ queryKey: ['fed-rounds'] });
    },
  });

  if (l1 || l2) {
    return (
      <div className="space-y-6">
        <SkeletonCard className="h-20" />
        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <SkeletonCard className="h-28" />
          <SkeletonCard className="h-28" />
          <SkeletonCard className="h-28" />
          <SkeletonCard className="h-28" />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-8">
      {/* Page Header */}
      <SectionHeader
        title="Platform Governance & Telemetry"
        subtitle="Monitor model baselines, trigger multi-party federated training, and inspect algorithmic fairness metrics."
      />

      {/* Top Telemetry Grid */}
      <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          label="Applicants"
          value={dash?.total_applicants ?? 0}
          color="blue"
          sub="Registered users"
        />
        <StatCard
          label="Institutions"
          value={dash?.total_institutions ?? 0}
          color="emerald"
          sub="Federated client nodes"
        />
        <StatCard
          label="Assessments"
          value={dash?.total_assessments ?? 0}
          color="purple"
          sub="Evaluations processed"
        />
        <StatCard
          label="System Status"
          value={dash?.system_status ?? 'OPERATIONAL'}
          color={dash?.system_status === 'OPERATIONAL' ? 'emerald' : 'rose'}
          sub="Engine health"
        />
      </div>

      {/* Model Performance Baselines */}
      <div className="grid lg:grid-cols-2 gap-6">
        {/* Centralized Model Baseline */}
        <div className="card p-6 flex flex-col justify-between space-y-4">
          <div>
            <div className="flex items-center justify-between border-b border-white/[0.06] pb-3 mb-4">
              <div className="flex items-center gap-2.5">
                <div className="w-8 h-8 rounded-lg bg-indigo-500/10 text-indigo-400 flex items-center justify-center border border-indigo-500/20">
                  <Cpu size={16} />
                </div>
                <div>
                  <h2 className="font-bold text-white text-base">Centralized Baseline Model</h2>
                  <p className="text-xs text-slate-400">Trained on pooled dataset (XGBoost)</p>
                </div>
              </div>
              <span className="text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 rounded bg-indigo-500/10 text-indigo-300 border border-indigo-500/20">
                Baseline
              </span>
            </div>

            {dash?.centralized_metrics ? (
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                {Object.entries(dash.centralized_metrics).map(([k, v]) => (
                  <div key={k} className="p-3 rounded-xl border border-white/[0.06] bg-slate-900/40 min-w-0">
                    <span className="text-[11px] font-medium text-slate-400 uppercase tracking-wider block truncate">
                      {k.replace(/_/g, ' ')}
                    </span>
                    <span className="text-base font-bold font-mono text-slate-200 mt-1 block truncate">
                      {typeof v === 'number' ? (v < 1 && v > 0 ? v.toFixed(4) : v) : String(v)}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-sm text-slate-500 py-4">No centralized metrics calculated.</p>
            )}
          </div>
        </div>

        {/* Federated Global Model */}
        <div className="card p-6 flex flex-col justify-between space-y-4">
          <div>
            <div className="flex items-center justify-between border-b border-white/[0.06] pb-3 mb-4">
              <div className="flex items-center gap-2.5">
                <div className="w-8 h-8 rounded-lg bg-emerald-500/10 text-emerald-400 flex items-center justify-center border border-emerald-500/20">
                  <Building2 size={16} />
                </div>
                <div>
                  <h2 className="font-bold text-white text-base">Federated Global Model</h2>
                  <p className="text-xs text-slate-400">Aggregated parameters via FedAvg</p>
                </div>
              </div>
              <span className="text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-300 border border-emerald-500/20">
                Federated
              </span>
            </div>

            {dash?.federated_metrics ? (
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                {Object.entries(dash.federated_metrics).map(([k, v]) => (
                  <div key={k} className="p-3 rounded-xl border border-white/[0.06] bg-slate-900/40 min-w-0">
                    <span className="text-[11px] font-medium text-slate-400 uppercase tracking-wider block truncate">
                      {k.replace(/_/g, ' ')}
                    </span>
                    <span className="text-base font-bold font-mono text-indigo-300 mt-1 block truncate">
                      {typeof v === 'number' ? (v < 1 && v > 0 ? v.toFixed(4) : v) : String(v)}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-sm text-slate-500 py-4">No federated training rounds run yet. Click below to initiate training.</p>
            )}
          </div>
        </div>
      </div>

      {/* Federated Training Orchestration Panel */}
      <div className="card p-6 space-y-6">
        <div className="flex items-center justify-between border-b border-white/[0.06] pb-4">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-indigo-600/20 text-indigo-400 flex items-center justify-center border border-indigo-500/30">
              <Play size={18} />
            </div>
            <div>
              <h2 className="font-bold text-white text-lg">Federated Averaging Orchestrator</h2>
              <p className="text-xs text-slate-400">Execute FedAvg across Bank A, Bank B, and FinTech C without moving local data</p>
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
            onClick={() => trainMutation.mutate()}
            disabled={trainMutation.isPending}
            className="btn-primary py-2.5 px-6 text-sm font-semibold flex items-center justify-center gap-2 sm:self-end"
          >
            {trainMutation.isPending ? (
              <><Spinner size={16} /> Executing FedAvg Aggregation…</>
            ) : (
              <><Play size={16} /> Start Federated Training</>
            )}
          </button>
        </div>

        {trainMutation.isError && <ErrorMessage message="Federated training run failed. Check server logs." />}

        {trainMutation.isSuccess && (
          <div className="rounded-xl bg-emerald-500/10 border border-emerald-500/20 p-4 text-sm text-emerald-300 flex items-center gap-3">
            <CheckCircle2 size={18} className="shrink-0" />
            <span className="leading-relaxed">
              Federated training completed successfully! New Global Model: <strong className="font-mono text-white">{trainMutation.data.global_model_version}</strong> (ROC-AUC: <strong className="font-mono text-white">{trainMutation.data.final_global_metrics?.roc_auc?.toFixed(4)}</strong>)
            </span>
          </div>
        )}

        {/* Federated Rounds Audit Log */}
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
                <tbody className="divide-y divide-white/[0.04] bg-slate-900/20">
                  {fedRounds.slice(0, 5).map(r => (
                    <tr key={r.id} className="hover:bg-white/[0.02]">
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

      {/* Algorithmic Fairness Audit */}
      <div className="card p-6 space-y-5">
        <div className="flex items-center justify-between border-b border-white/[0.06] pb-3">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-indigo-500/10 text-indigo-400 flex items-center justify-center border border-indigo-500/20">
              <ShieldAlert size={16} />
            </div>
            <div>
              <h2 className="font-bold text-white text-base">Algorithmic Fairness & Bias Audit</h2>
              <p className="text-xs text-slate-400">Demographic parity & equal opportunity metrics across protected attributes</p>
            </div>
          </div>
        </div>

        {fairness ? (
          <div className="space-y-5">
            <div className="flex items-center justify-between text-xs text-slate-400 bg-slate-900/40 p-3 rounded-xl border border-white/[0.06]">
              <span>Protected Group Attribute: <strong className="text-indigo-300 font-semibold uppercase ml-1">{fairness.group_attribute}</strong></span>
              <span className="text-slate-500">Evaluated on model test split</span>
            </div>

            {/* Group Metric Cards */}
            <div className="grid sm:grid-cols-2 gap-4">
              {Object.entries(fairness.group_metrics).map(([group, m]) => (
                <div key={group} className="rounded-xl border border-white/[0.06] bg-slate-900/30 p-4 space-y-3">
                  <div className="flex items-center justify-between border-b border-white/[0.04] pb-2">
                    <span className="text-sm font-bold text-slate-200">Cohort: {group}</span>
                    <span className="text-xs font-mono text-slate-400 bg-slate-800 px-2 py-0.5 rounded border border-slate-700">N = {m.n}</span>
                  </div>
                  <div className="space-y-2 text-xs">
                    <div className="flex justify-between items-center text-slate-400">
                      <span>Approval Rate</span>
                      <span className="font-mono font-semibold text-slate-200">{(m.approval_rate * 100).toFixed(2)}%</span>
                    </div>
                    <div className="flex justify-between items-center text-slate-400">
                      <span>True Positive Rate (TPR)</span>
                      <span className="font-mono font-semibold text-slate-200">{(m.true_positive_rate * 100).toFixed(2)}%</span>
                    </div>
                  </div>
                </div>
              ))}
            </div>

            {/* Disparity Summary Table */}
            <div className="rounded-xl border border-white/[0.06] bg-slate-900/40 p-4 space-y-3">
              <h3 className="text-xs font-semibold text-slate-400 uppercase tracking-wider">Disparity Summary</h3>
              <div className="grid sm:grid-cols-2 gap-4 text-xs">
                <div className="flex justify-between items-center p-3 rounded-lg border border-white/[0.04] bg-white/[0.01]">
                  <span className="text-slate-400">Demographic Parity Disparity</span>
                  <span className="font-mono font-bold text-indigo-300 text-sm">{fairness.demographic_parity_difference.toFixed(4)}</span>
                </div>
                <div className="flex justify-between items-center p-3 rounded-lg border border-white/[0.04] bg-white/[0.01]">
                  <span className="text-slate-400">Equal Opportunity Disparity</span>
                  <span className="font-mono font-bold text-indigo-300 text-sm">{fairness.equal_opportunity_difference.toFixed(4)}</span>
                </div>
              </div>
            </div>
          </div>
        ) : (
          <p className="text-sm text-slate-500 py-4">Fairness evaluation unavailable.</p>
        )}
      </div>

      {/* Footer Info */}
      <div className="flex items-center gap-2 text-xs text-slate-500 px-1">
        <Database size={14} className="text-indigo-400 shrink-0" />
        <span>Active Engine Mode: <span className="font-mono text-slate-300 font-semibold">{dash?.data_mode ?? 'Synthetic Home Credit 20k'}</span></span>
      </div>
    </div>
  );
}
