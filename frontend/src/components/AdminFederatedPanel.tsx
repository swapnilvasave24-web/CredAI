import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Play, CheckCircle, XCircle, Send, AlertCircle, Network } from 'lucide-react';
import {
  getAdminFederatedInstitutions,
  getAdminFederatedRounds,
  createAdminFederatedRound,
  approveAdminFederatedRound,
  rejectAdminFederatedRound,
  publishAdminFederatedRound,
} from '../services/api';

export default function AdminFederatedPanel() {
  const qc = useQueryClient();
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [minParticipants, setMinParticipants] = useState(2);
  const [localEpochs, setLocalEpochs] = useState(1);
  const [errorMsg, setErrorMsg] = useState('');

  const { data: institutions = [] } = useQuery({
    queryKey: ['admin-fed-institutions'],
    queryFn: getAdminFederatedInstitutions,
  });
  const { data: rounds = [] } = useQuery({
    queryKey: ['admin-fed-rounds'],
    queryFn: getAdminFederatedRounds,
  });

  const refreshAll = () => {
    qc.invalidateQueries({ queryKey: ['admin-fed-institutions'] });
    qc.invalidateQueries({ queryKey: ['admin-fed-rounds'] });
  };

  const runMut = useMutation({
    mutationFn: () =>
      createAdminFederatedRound({
        selected_institution_ids: selectedIds,
        min_participants: minParticipants,
        local_epochs: localEpochs,
        aggregation_strategy: 'fedavg',
      }),
    onSuccess: () => {
      setErrorMsg('');
      refreshAll();
    },
    onError: (err: any) => setErrorMsg(err?.response?.data?.detail || 'Federated round failed.'),
  });

  const approveMut = useMutation({ mutationFn: approveAdminFederatedRound, onSuccess: refreshAll });
  const rejectMut = useMutation({ mutationFn: rejectAdminFederatedRound, onSuccess: refreshAll });
  const publishMut = useMutation({ mutationFn: publishAdminFederatedRound, onSuccess: refreshAll });

  const toggleId = (id: number) =>
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  return (
    <div className="space-y-6">
      {errorMsg && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/20 text-rose-400 text-xs flex items-center gap-2">
          <AlertCircle size={15} /> {errorMsg}
        </div>
      )}

      {/* Institution Participation & Readiness */}
      <div className="card overflow-hidden">
        <div className="px-5 py-3.5 border-b border-white/[0.06] flex items-center justify-between">
          <span className="font-semibold text-white text-sm flex items-center gap-2">
            <Network size={16} className="text-indigo-400" /> Participating Institutions & Local Model Readiness
          </span>
          <span className="text-xs text-slate-400">{selectedIds.length} selected</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-900/70 text-slate-400 uppercase">
              <tr>
                <th className="px-4 py-2.5">Select</th>
                <th className="px-4 py-2.5">Institution</th>
                <th className="px-4 py-2.5">Local Version</th>
                <th className="px-4 py-2.5">Algorithm</th>
                <th className="px-4 py-2.5">Samples</th>
                <th className="px-4 py-2.5">FedAvg Eligible</th>
                <th className="px-4 py-2.5">Deployed Global</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.04]">
              {institutions.map((inst: any) => (
                <tr key={inst.institution_id}>
                  <td className="px-4 py-2.5">
                    <input
                      type="checkbox"
                      checked={selectedIds.includes(inst.institution_id)}
                      onChange={() => toggleId(inst.institution_id)}
                      className="rounded border-white/20 bg-slate-900 text-indigo-500"
                    />
                  </td>
                  <td className="px-4 py-2.5 font-medium text-white">{inst.institution_name}</td>
                  <td className="px-4 py-2.5 font-mono text-slate-300">{inst.latest_local_version || '—'}</td>
                  <td className="px-4 py-2.5 text-slate-300">{inst.latest_algorithm || '—'}</td>
                  <td className="px-4 py-2.5 font-mono">{inst.sample_count}</td>
                  <td className="px-4 py-2.5">
                    {inst.eligible_for_federation ? (
                      <span className="text-emerald-400 font-semibold">Eligible</span>
                    ) : (
                      <span className="text-slate-500">Not Ready</span>
                    )}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-indigo-300">{inst.deployed_global_version || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Round Configuration */}
      <div className="card p-5 flex flex-wrap items-end gap-4">
        <div>
          <label className="block text-xs text-slate-400 mb-1">Min Participants</label>
          <input
            type="number"
            min={1}
            max={20}
            value={minParticipants}
            onChange={(e) => setMinParticipants(Number(e.target.value))}
            className="input-field w-28 text-sm"
          />
        </div>
        <div>
          <label className="block text-xs text-slate-400 mb-1">Local Epochs</label>
          <input
            type="number"
            min={1}
            max={10}
            value={localEpochs}
            onChange={(e) => setLocalEpochs(Number(e.target.value))}
            className="input-field w-28 text-sm"
          />
        </div>
        <button
          type="button"
          disabled={selectedIds.length === 0 || runMut.isPending}
          onClick={() => runMut.mutate()}
          className="btn-primary"
        >
          <Play size={15} />
          {runMut.isPending ? 'Aggregating FedAvg...' : 'Start Federated Round'}
        </button>
      </div>

      {/* Round History & Approval Controls */}
      <div className="card overflow-hidden">
        <div className="px-5 py-3.5 border-b border-white/[0.06] font-semibold text-white text-sm">
          Federated Round History & Global Model Governance
        </div>
        <div className="divide-y divide-white/[0.05]">
          {rounds.map((r: any) => (
            <div key={r.id} className="p-4 flex flex-wrap items-center justify-between gap-4">
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-white text-sm">Round #{r.round_number}</span>
                  <span className="px-2 py-0.5 rounded text-[11px] font-semibold bg-indigo-500/15 text-indigo-300">
                    {r.status}
                  </span>
                  <span className="text-xs font-mono text-slate-400">{r.global_model_version || '—'}</span>
                </div>
                <div className="text-xs text-slate-400 font-mono">
                  ROC-AUC: {r.global_metrics?.roc_auc ?? '—'} · PR-AUC: {r.global_metrics?.pr_auc ?? '—'} · F1:{' '}
                  {r.global_metrics?.f1 ?? '—'}
                </div>
              </div>
              <div className="flex items-center gap-2">
                {r.status === 'AGGREGATED' && (
                  <>
                    <button
                      type="button"
                      onClick={() => approveMut.mutate(r.id)}
                      className="px-3 py-1.5 rounded-lg bg-emerald-500/15 text-emerald-400 hover:bg-emerald-500/25 text-xs font-semibold inline-flex items-center gap-1"
                    >
                      <CheckCircle size={13} /> Approve
                    </button>
                    <button
                      type="button"
                      onClick={() => rejectMut.mutate(r.id)}
                      className="px-3 py-1.5 rounded-lg bg-rose-500/15 text-rose-400 hover:bg-rose-500/25 text-xs font-semibold inline-flex items-center gap-1"
                    >
                      <XCircle size={13} /> Reject
                    </button>
                  </>
                )}
                {r.status === 'APPROVED' && (
                  <button
                    type="button"
                    onClick={() => publishMut.mutate(r.id)}
                    className="btn-primary text-xs py-1.5 px-3"
                  >
                    <Send size={13} /> Publish to Institutions
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
