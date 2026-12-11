import { useState, useEffect, useRef } from 'react';
import {
  GitMerge, Server, Building2, Shield, Play, RotateCcw,
  CheckCircle2, Activity, Terminal, AlertCircle, RefreshCw,
} from 'lucide-react';
import { getFederatedStatus, getFederatedRounds, startFederatedTraining } from '../services/api';
import { FederatedStatus, FederatedRound } from '../types';
import { Spinner } from './UI';

interface FederatedNetworkVisualizerProps {
  onTrainingComplete?: (result: any) => void;
  className?: string;
}

interface NodeDisplayInfo {
  id: string;
  name: string;
  type: string;
  samples: number;
  color: string;
  accentBorder: string;
}

const DEFAULT_NODES: NodeDisplayInfo[] = [
  {
    id: 'bank_a',
    name: 'Bank A',
    type: 'Tier-1 Commercial',
    samples: 4000,
    color: 'from-blue-500/20 to-indigo-500/20 text-blue-400',
    accentBorder: 'border-blue-500/30',
  },
  {
    id: 'bank_b',
    name: 'Bank B',
    type: 'Regional Retail',
    samples: 4000,
    color: 'from-violet-500/20 to-purple-500/20 text-violet-400',
    accentBorder: 'border-violet-500/30',
  },
  {
    id: 'fintech_c',
    name: 'FinTech C',
    type: 'Digital Alternative',
    samples: 4000,
    color: 'from-emerald-500/20 to-teal-500/20 text-emerald-400',
    accentBorder: 'border-emerald-500/30',
  },
];

export default function FederatedNetworkVisualizer({
  onTrainingComplete,
  className = '',
}: FederatedNetworkVisualizerProps) {
  const [fedStatus, setFedStatus] = useState<FederatedStatus | null>(null);
  const [rounds, setRounds] = useState<FederatedRound[]>([]);
  const [loading, setLoading] = useState(true);
  const [trainingLoading, setTrainingLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [logs, setLogs] = useState<string[]>([]);

  const logContainerRef = useRef<HTMLDivElement>(null);

  const addLog = (msg: string) => {
    const timestamp = new Date().toLocaleTimeString();
    setLogs(prev => [...prev.slice(-30), `[${timestamp}] ${msg}`]);
  };

  const loadFederatedData = async () => {
    try {
      setError(null);
      const [statusRes, roundsRes] = await Promise.all([
        getFederatedStatus(),
        getFederatedRounds(),
      ]);
      setFedStatus(statusRes);
      setRounds(roundsRes);

      // Generate real logs from backend round history
      const backendLogs: string[] = [
        'System connected to FedAvg coordinator.',
        'Privacy Protocol: Differential Privacy (L2-norm clipping + Gaussian noise) active.',
      ];
      if (roundsRes.length > 0) {
        roundsRes.forEach(r => {
          const m = r.metrics?.global_metrics;
          const dp = r.metrics?.differential_privacy;
          const clients = Array.isArray(r.participating_clients)
            ? r.participating_clients.join(', ')
            : String(r.participating_clients);
          const aucStr = m?.roc_auc !== undefined ? `ROC-AUC: ${m.roc_auc.toFixed(4)}` : '';
          const lossStr = m?.log_loss !== undefined ? `Log-Loss: ${m.log_loss.toFixed(4)}` : '';
          const dpStr = dp?.epsilon !== undefined ? `DP ε: ${dp.epsilon.toFixed(2)}` : '';
          backendLogs.push(
            `[Round ${r.round_number}] Aggregated (${clients}). ${aucStr} ${lossStr} ${dpStr}`.trim()
          );
        });
      } else {
        backendLogs.push('No federated rounds recorded yet. Click "Run Federated Training" to initiate.');
      }
      setLogs(backendLogs);
    } catch (err: any) {
      setError(err?.response?.data?.detail || err?.message || 'Failed to fetch federated status.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadFederatedData();
  }, []);

  useEffect(() => {
    if (logContainerRef.current) {
      logContainerRef.current.scrollTop = logContainerRef.current.scrollHeight;
    }
  }, [logs]);

  const handleStartTraining = async () => {
    setTrainingLoading(true);
    addLog('Initiating multi-node federated training run (3 rounds, 20 local epochs)...');
    try {
      const res = await startFederatedTraining(3, 20);
      addLog(`Federated training run completed. Global version: ${res.global_model_version}`);
      if (res.final_global_metrics?.roc_auc) {
        addLog(`Final Holdout ROC-AUC: ${res.final_global_metrics.roc_auc.toFixed(4)}`);
      }
      await loadFederatedData();
      onTrainingComplete?.(res);
    } catch (err: any) {
      const msg = err?.response?.data?.detail || err?.message || 'Training failed';
      addLog(`Training error: ${msg}`);
      setError(msg);
    } finally {
      setTrainingLoading(false);
    }
  };

  // Derive dynamic node info from latest round client metrics
  const latestRound = rounds.length > 0 ? rounds[rounds.length - 1] : null;
  const clientMetrics = latestRound?.metrics?.client_metrics || {};

  const nodes = DEFAULT_NODES.map(node => {
    const cm = clientMetrics[node.id];
    return {
      ...node,
      samples: cm?.n_samples ?? node.samples,
    };
  });

  const globalMetrics = latestRound?.metrics?.global_metrics || fedStatus?.global_metrics;
  const dpMetrics = latestRound?.metrics?.differential_privacy || fedStatus?.differential_privacy;
  const currentRoundNum = latestRound?.round_number ?? (fedStatus?.latest_round ?? 0);
  const isCompleted = fedStatus?.status === 'COMPLETED' || rounds.length > 0;

  return (
    <div
      role="region"
      aria-label="Live Federated Learning Visualizer"
      className={`card p-6 md:p-8 space-y-6 relative overflow-hidden border border-indigo-500/30 ${className}`}
    >
      {/* Background ambient lighting */}
      <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[550px] h-[550px] bg-indigo-600/10 rounded-full blur-3xl pointer-events-none" />

      {/* Header bar */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-white/[0.06] pb-5 relative z-10">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-indigo-500/10 border border-indigo-500/20 text-indigo-400 flex items-center justify-center">
            <GitMerge size={20} aria-hidden="true" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-lg font-bold text-white">Live Federated Learning Orchestrator</h2>
              <span
                className={`text-[10px] font-mono uppercase px-2 py-0.5 rounded font-bold border ${
                  trainingLoading
                    ? 'bg-amber-500/20 text-amber-300 border-amber-500/30 animate-pulse'
                    : isCompleted
                    ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/30'
                    : 'bg-slate-800 text-slate-400 border-slate-700'
                }`}
              >
                {trainingLoading ? 'Training in Progress' : isCompleted ? `Active: Round ${currentRoundNum}` : 'Standby'}
              </span>
            </div>
            <p className="text-xs text-slate-400 mt-0.5">
              Multi-party FedAvg parameter aggregation with differential privacy and client isolation.
            </p>
          </div>
        </div>

        {/* Action buttons */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleStartTraining}
            disabled={trainingLoading}
            className="btn-primary text-xs py-2 px-4 flex items-center gap-2 shadow-lg shadow-indigo-600/30"
            aria-label="Run Federated Training"
          >
            {trainingLoading ? (
              <>
                <Spinner size={13} />
                <span>Aggregating…</span>
              </>
            ) : (
              <>
                <Play size={13} aria-hidden="true" />
                <span>Run Federated Training</span>
              </>
            )}
          </button>

          <button
            type="button"
            onClick={loadFederatedData}
            disabled={loading || trainingLoading}
            className="text-xs px-2.5 py-2 rounded-lg border border-white/[0.08] bg-white/[0.02] text-slate-400 hover:text-slate-200 transition-colors"
            title="Refresh Status"
            aria-label="Refresh Status"
          >
            <RefreshCw size={13} className={loading ? 'animate-spin' : ''} aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Error state alert */}
      {error && (
        <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/30 text-red-300 text-xs flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertCircle size={15} className="text-red-400 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
          <button
            type="button"
            onClick={loadFederatedData}
            className="underline hover:text-white ml-3 text-[11px]"
          >
            Retry
          </button>
        </div>
      )}

      {/* Pipeline Status Stepper */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 relative z-10 text-xs font-medium">
        {[
          { step: 1, label: '1. Local Worker Isolation', sub: 'Nodes train on private data volumes' },
          { step: 2, label: '2. DP Noise & Clipping', sub: 'L2 norm clip + Gaussian perturbation' },
          { step: 3, label: '3. FedAvg Aggregation', sub: 'Sample-weighted gradient averaging' },
          { step: 4, label: '4. Holdout Evaluation', sub: 'Evaluated on shared untouched holdout' },
        ].map(item => (
          <div
            key={item.step}
            className={`p-3 rounded-xl border transition-all ${
              trainingLoading
                ? 'bg-indigo-600/20 border-indigo-500/50 text-indigo-200 shadow-md shadow-indigo-500/10'
                : isCompleted
                ? 'bg-emerald-500/5 border-emerald-500/20 text-emerald-300'
                : 'bg-white/[0.01] border-white/[0.05] text-slate-500'
            }`}
          >
            <div className="flex items-center justify-between mb-1">
              <span className="font-bold">{item.label}</span>
              {isCompleted ? (
                <CheckCircle2 size={13} className="text-emerald-400" aria-hidden="true" />
              ) : trainingLoading ? (
                <span className="w-2 h-2 rounded-full bg-indigo-400 animate-ping" />
              ) : null}
            </div>
            <p className="text-[11px] opacity-80">{item.sub}</p>
          </div>
        ))}
      </div>

      {/* Visual Canvas Diagram */}
      <div className="relative h-[320px] rounded-2xl bg-slate-950/90 border border-white/[0.06] overflow-hidden p-6">
        <div
          className="absolute inset-0 opacity-15 pointer-events-none"
          style={{
            backgroundImage: 'radial-gradient(circle, rgba(99,102,241,0.2) 1px, transparent 1px)',
            backgroundSize: '24px 24px',
          }}
        />

        {/* Central Hub: CredAI Coordinator */}
        <div className="absolute top-[26%] left-1/2 -translate-x-1/2 -translate-y-1/2 z-20 flex flex-col items-center">
          <div className="relative">
            {trainingLoading && (
              <>
                <div className="absolute inset-0 rounded-2xl bg-indigo-500/30 animate-ping" />
                <div className="absolute -inset-3 rounded-3xl border border-indigo-400/40 animate-pulse" />
              </>
            )}
            <div className="w-16 h-16 rounded-2xl bg-gradient-to-br from-indigo-500 via-indigo-600 to-violet-700 flex items-center justify-center shadow-xl shadow-indigo-600/40 border border-indigo-300/30">
              <Server size={28} className="text-white" aria-hidden="true" />
            </div>
          </div>
          <div className="mt-2 text-center">
            <span className="font-bold text-white text-xs block">CredAI Aggregation Coordinator</span>
            <span className="font-mono text-[10px] text-indigo-300">
              {fedStatus?.run_id ? `Run: ${fedStatus.run_id}` : 'Standby Server'}
            </span>
          </div>
        </div>

        {/* SVG Connecting lines */}
        <svg className="absolute inset-0 w-full h-full pointer-events-none z-10" aria-hidden="true">
          <defs>
            <linearGradient id="lineGrad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="#6366f1" stopOpacity="0.4" />
              <stop offset="100%" stopColor="#a855f7" stopOpacity="0.2" />
            </linearGradient>
          </defs>
          <line x1="20%" y1="75%" x2="50%" y2="26%" stroke="url(#lineGrad)" strokeWidth="2" strokeDasharray="4 4" />
          <line x1="50%" y1="78%" x2="50%" y2="26%" stroke="url(#lineGrad)" strokeWidth="2" strokeDasharray="4 4" />
          <line x1="80%" y1="75%" x2="50%" y2="26%" stroke="url(#lineGrad)" strokeWidth="2" strokeDasharray="4 4" />
        </svg>

        {/* Institution Client Nodes with Real Partitions */}
        <div className="absolute bottom-4 inset-x-4 flex justify-around items-end z-20">
          {nodes.map(node => (
            <div
              key={node.id}
              className={`p-3.5 rounded-xl border bg-slate-900/90 shadow-lg text-center w-40 sm:w-48 transition-all ${node.accentBorder} ${
                trainingLoading ? 'ring-2 ring-indigo-500/40 scale-105' : ''
              }`}
            >
              <div className="flex items-center justify-center gap-1.5 mb-1.5">
                <Building2 size={14} className={node.color} aria-hidden="true" />
                <span className="font-bold text-white text-xs">{node.name}</span>
                <Shield size={12} className="text-emerald-400" aria-hidden="true" />
              </div>
              <p className="text-[10px] text-slate-400">{node.type}</p>
              <div className="mt-2 pt-2 border-t border-white/[0.05] flex justify-between items-center text-[10px] font-mono text-slate-300">
                <span>{node.samples.toLocaleString()} records</span>
                <span className="text-emerald-400">Isolated</span>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Real-time Telemetry & Live Terminal */}
      <div className="grid md:grid-cols-12 gap-5 items-stretch relative z-10">
        {/* Differential Privacy & Metrics */}
        <div className="md:col-span-5 space-y-3 bg-slate-900/60 p-4 rounded-xl border border-white/[0.06]">
          <span className="text-xs font-semibold text-slate-400 uppercase tracking-wider block">
            Holdout Evaluation & Privacy Bounds
          </span>
          <div className="grid grid-cols-2 gap-3">
            <div className="p-3 rounded-lg bg-white/[0.02] border border-white/[0.04]">
              <span className="text-[11px] text-slate-500 block">Global Holdout ROC-AUC</span>
              <span className="font-mono font-bold text-indigo-300 text-base">
                {globalMetrics?.roc_auc !== undefined ? globalMetrics.roc_auc.toFixed(4) : 'N/A'}
              </span>
            </div>
            <div className="p-3 rounded-lg bg-white/[0.02] border border-white/[0.04]">
              <span className="text-[11px] text-slate-500 block">Cross-Entropy Loss</span>
              <span className="font-mono font-bold text-slate-200 text-base">
                {globalMetrics?.log_loss !== undefined ? globalMetrics.log_loss.toFixed(4) : 'N/A'}
              </span>
            </div>
          </div>
          <div className="p-3 rounded-lg bg-emerald-500/5 border border-emerald-500/20 text-xs text-emerald-300 space-y-1">
            <div className="flex items-center gap-1.5 font-bold">
              <Shield size={14} className="text-emerald-400" aria-hidden="true" />
              <span>Differential Privacy Bound</span>
            </div>
            <p className="text-[11px] text-emerald-400/80 leading-relaxed">
              {dpMetrics?.epsilon !== undefined
                ? `Active DP budget: ε = ${dpMetrics.epsilon.toFixed(2)}, δ = ${dpMetrics.delta ?? '1e-5'} with L2 gradient clipping at ${dpMetrics.clip_norm ?? 1.0}.`
                : 'Differential Privacy active: Client gradients clipped at 1.0 norm with Gaussian noise.'}
            </p>
          </div>
        </div>

        {/* Live Terminal Log Output */}
        <div className="md:col-span-7 bg-slate-950 p-4 rounded-xl border border-white/[0.08] flex flex-col justify-between font-mono text-xs">
          <div className="flex items-center justify-between pb-2 border-b border-white/[0.06] mb-2 text-slate-500">
            <div className="flex items-center gap-2">
              <Terminal size={14} className="text-indigo-400" aria-hidden="true" />
              <span className="text-[11px] text-slate-400">Federated Orchestrator Telemetry</span>
            </div>
            <span className="text-[10px] text-slate-600">
              {fedStatus?.global_model_version || 'FedAvg'}
            </span>
          </div>

          <div
            ref={logContainerRef}
            aria-live="polite"
            className="space-y-1 h-36 overflow-y-auto text-[11px] text-slate-300 leading-relaxed pr-2"
          >
            {logs.map((log, idx) => (
              <div key={idx} className="flex items-start gap-1.5">
                <span className="text-indigo-400 select-none">›</span>
                <span
                  className={
                    log.includes('Convergence') || log.includes('completed')
                      ? 'text-emerald-300'
                      : log.includes('error')
                      ? 'text-red-400'
                      : 'text-slate-300'
                  }
                >
                  {log}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
