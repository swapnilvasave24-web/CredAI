import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Upload, Play, CheckCircle2, AlertCircle, Cpu, Globe, Trash2 } from 'lucide-react';
import {
  uploadInstitutionDataset,
  getInstitutionDatasets,
  deleteInstitutionDataset,
  startInstitutionLocalTraining,
  getInstitutionLocalModels,
  activateInstitutionLocalModel,
  getInstitutionFederatedStatus,
} from '../services/api';

export default function InstitutionTrainingPanel() {
  const qc = useQueryClient();
  const [selectedDatasetId, setSelectedDatasetId] = useState<number | null>(null);
  const [algorithm, setAlgorithm] = useState<'logistic_regression' | 'xgboost'>('logistic_regression');
  const [errorMsg, setErrorMsg] = useState('');

  const { data: datasets = [] } = useQuery({ queryKey: ['inst-datasets'], queryFn: getInstitutionDatasets });
  const { data: models = [] } = useQuery({ queryKey: ['inst-models'], queryFn: getInstitutionLocalModels });
  const { data: fedStatus } = useQuery({ queryKey: ['inst-fed-status'], queryFn: getInstitutionFederatedStatus });

  const uploadMut = useMutation({
    mutationFn: uploadInstitutionDataset,
    onSuccess: (ds) => {
      setErrorMsg('');
      setSelectedDatasetId(ds.id);
      qc.invalidateQueries({ queryKey: ['inst-datasets'] });
    },
    onError: (err: any) => setErrorMsg(err?.response?.data?.detail || 'Dataset upload failed.'),
  });

  const trainMut = useMutation({
    mutationFn: () => startInstitutionLocalTraining(selectedDatasetId || datasets[0]?.id, algorithm),
    onSuccess: () => {
      setErrorMsg('');
      qc.invalidateQueries({ queryKey: ['inst-models'] });
      qc.invalidateQueries({ queryKey: ['inst-fed-status'] });
    },
    onError: (err: any) => setErrorMsg(err?.response?.data?.detail || 'Training failed.'),
  });

  const activateMut = useMutation({
    mutationFn: activateInstitutionLocalModel,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['inst-models'] }),
  });

  const deleteDsMut = useMutation({
    mutationFn: deleteInstitutionDataset,
    onSuccess: (_data, deletedId) => {
      if (selectedDatasetId === deletedId) setSelectedDatasetId(null);
      qc.invalidateQueries({ queryKey: ['inst-datasets'] });
    },
    onError: (err: any) => setErrorMsg(err?.response?.data?.detail || 'Failed to delete dataset.'),
  });

  const activeDsId = selectedDatasetId || datasets[0]?.id;
  const latestModel = models[0];

  return (
    <div className="space-y-6">
      {errorMsg && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/20 text-rose-400 text-xs flex items-center gap-2">
          <AlertCircle size={15} /> {errorMsg}
        </div>
      )}

      {/* Federated Status Banner */}
      <div className="card p-4 flex flex-wrap items-center justify-between gap-4 border-indigo-500/20">
        <div className="flex items-center gap-3">
          <Globe size={18} className="text-indigo-400" />
          <div>
            <div className="text-xs text-slate-400">Deployed Global Federated Model</div>
            <div className="text-sm font-mono font-semibold text-white">
              {fedStatus?.deployed_global_version || 'None deployed yet'}
            </div>
          </div>
        </div>
        <div className="text-xs">
          <span className={`px-2.5 py-1 rounded-full font-semibold ${
            fedStatus?.eligible_for_federation
              ? 'bg-emerald-500/15 text-emerald-400'
              : 'bg-slate-800 text-slate-400'
          }`}>
            {fedStatus?.eligible_for_federation ? 'FedAvg Eligible (Logistic Regression)' : 'Train Logistic Regression for FedAvg'}
          </span>
        </div>
      </div>

      {/* Dataset Upload & Local Training Config */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="card p-5 space-y-4">
          <h3 className="font-semibold text-white text-sm flex items-center gap-2">
            <Upload size={16} className="text-indigo-400" /> 1. Authorized Training Dataset
          </h3>
          <label className="block border border-dashed border-white/15 rounded-xl p-4 text-center cursor-pointer hover:border-indigo-400/50 transition-colors">
            <input
              type="file"
              accept=".csv"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) uploadMut.mutate(f);
              }}
            />
            <span className="text-xs text-slate-300">
              {uploadMut.isPending ? 'Validating & storing CSV...' : 'Click to upload institution CSV dataset'}
            </span>
          </label>
          <div className="space-y-2 max-h-40 overflow-y-auto">
            {datasets.map((ds: any) => (
              <div
                key={ds.id}
                onClick={() => setSelectedDatasetId(ds.id)}
                className={`p-2.5 rounded-lg border text-xs flex items-center justify-between cursor-pointer ${
                  activeDsId === ds.id ? 'border-indigo-500 bg-indigo-500/10' : 'border-white/[0.06] bg-slate-900/50'
                }`}
              >
                <div>
                  <div className="font-medium text-white">{ds.filename}</div>
                  <div className="text-slate-400">{ds.row_count} rows</div>
                </div>
                <div className="flex items-center gap-2">
                  <span className={`px-2 py-0.5 rounded font-semibold ${
                    ds.validation_status === 'VALID' ? 'bg-emerald-500/15 text-emerald-400' : 'bg-rose-500/15 text-rose-400'
                  }`}>
                    {ds.validation_status}
                  </span>
                  <button
                    type="button"
                    title="Remove dataset"
                    disabled={deleteDsMut.isPending}
                    onClick={(e) => {
                      e.stopPropagation();
                      deleteDsMut.mutate(ds.id);
                    }}
                    className="text-rose-400 hover:text-rose-300 p-1 rounded hover:bg-rose-500/10 transition-colors"
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="card p-5 space-y-4">
          <h3 className="font-semibold text-white text-sm flex items-center gap-2">
            <Cpu size={16} className="text-indigo-400" /> 2. Local Model Training
          </h3>
          <div>
            <label className="block text-xs text-slate-400 mb-1.5">Algorithm</label>
            <select
              value={algorithm}
              onChange={(e) => setAlgorithm(e.target.value as any)}
              className="input-field w-full text-sm"
            >
              <option value="logistic_regression">Logistic Regression (FedAvg Compatible)</option>
              <option value="xgboost">XGBoost (Local Only — Not FedAvg Compatible)</option>
            </select>
          </div>
          <button
            type="button"
            disabled={!activeDsId || trainMut.isPending}
            onClick={() => trainMut.mutate()}
            className="btn-primary w-full justify-center"
          >
            <Play size={15} />
            {trainMut.isPending ? 'Training Local Model...' : 'Start Local Training'}
          </button>

          {latestModel && (
            <div className="pt-3 border-t border-white/[0.06] grid grid-cols-4 gap-2 text-center">
              <div className="p-2 rounded-lg bg-slate-900/70">
                <div className="text-[11px] text-slate-400">ROC-AUC</div>
                <div className="text-sm font-bold font-mono text-indigo-300">{latestModel.metrics?.roc_auc ?? '—'}</div>
              </div>
              <div className="p-2 rounded-lg bg-slate-900/70">
                <div className="text-[11px] text-slate-400">PR-AUC</div>
                <div className="text-sm font-bold font-mono text-emerald-300">{latestModel.metrics?.pr_auc ?? '—'}</div>
              </div>
              <div className="p-2 rounded-lg bg-slate-900/70">
                <div className="text-[11px] text-slate-400">F1</div>
                <div className="text-sm font-bold font-mono text-white">{latestModel.metrics?.f1 ?? '—'}</div>
              </div>
              <div className="p-2 rounded-lg bg-slate-900/70">
                <div className="text-[11px] text-slate-400">Brier</div>
                <div className="text-sm font-bold font-mono text-slate-300">{latestModel.metrics?.brier_score ?? '—'}</div>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Local Model Version History */}
      <div className="card overflow-hidden">
        <div className="px-5 py-3.5 border-b border-white/[0.06] font-semibold text-white text-sm">
          Local Model Version History
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-900/70 text-slate-400 uppercase">
              <tr>
                <th className="px-4 py-2.5">Version</th>
                <th className="px-4 py-2.5">Algorithm</th>
                <th className="px-4 py-2.5">Samples</th>
                <th className="px-4 py-2.5">ROC-AUC</th>
                <th className="px-4 py-2.5">PR-AUC</th>
                <th className="px-4 py-2.5">FedAvg</th>
                <th className="px-4 py-2.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.04]">
              {models.map((m: any) => (
                <tr key={m.id}>
                  <td className="px-4 py-2.5 font-mono text-white">{m.version}</td>
                  <td className="px-4 py-2.5 text-slate-300">{m.algorithm}</td>
                  <td className="px-4 py-2.5 font-mono">{m.sample_count}</td>
                  <td className="px-4 py-2.5 font-mono">{m.metrics?.roc_auc ?? '—'}</td>
                  <td className="px-4 py-2.5 font-mono">{m.metrics?.pr_auc ?? '—'}</td>
                  <td className="px-4 py-2.5">
                    {m.eligible_for_federation ? (
                      <span className="text-emerald-400">Eligible</span>
                    ) : (
                      <span className="text-slate-500">Local Only</span>
                    )}
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    {m.is_active ? (
                      <span className="inline-flex items-center gap-1 text-emerald-400 font-semibold">
                        <CheckCircle2 size={13} /> Active
                      </span>
                    ) : (
                      <button
                        type="button"
                        onClick={() => activateMut.mutate(m.id)}
                        className="text-indigo-400 hover:text-indigo-300 font-semibold"
                      >
                        Activate
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
