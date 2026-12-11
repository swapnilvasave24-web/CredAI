import { useParams, useLocation } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { getAssessment } from '../services/api';
import type { AssessmentResult } from '../types';
import { ScoreRing, RiskBadge, RecoBadge, ShapChart, SkeletonCard, SectionHeader, formatAssessmentDateTime } from '../components/UI';
import { AlertTriangle, ShieldCheck, Cpu } from 'lucide-react';
import WhatIfSimulator from '../components/WhatIfSimulator';


function RecommendationBox({ rec }: { rec: string }) {
  const cfg = {
    ELIGIBLE: {
      bg: 'bg-emerald-500/10 border-emerald-500/20 text-emerald-300',
      title: 'Eligible for Consideration',
      body: 'Based on CredAI\'s model evaluation, your risk metrics fall within standard credit tolerance limits.'
    },
    REVIEW_REQUIRED: {
      bg: 'bg-amber-500/10 border-amber-500/20 text-amber-300',
      title: 'Manual Review Recommended',
      body: 'Your profile has mixed credit signals (e.g. debt ratio or term length). Requires secondary underwriting.'
    },
    NOT_ELIGIBLE: {
      bg: 'bg-rose-500/10 border-rose-500/20 text-rose-300',
      title: 'Elevated Risk Profile',
      body: 'Model outputs indicate higher default risk under current financial parameters. Consider lowering credit amount or extending term.'
    },
  }[rec] ?? {
    bg: 'bg-slate-800 border-slate-700 text-slate-300',
    title: rec,
    body: ''
  };

  return (
    <div className={`rounded-2xl border ${cfg.bg} p-6 space-y-2`}>
      <div className="flex items-center gap-2">
        <ShieldCheck size={20} className="shrink-0" />
        <h3 className="font-bold text-lg">{cfg.title}</h3>
      </div>
      <p className="text-sm leading-relaxed opacity-90">{cfg.body}</p>
    </div>
  );
}

export default function CreditResult() {
  const { id } = useParams<{ id: string }>();
  const location = useLocation();
  const preloaded = location.state as AssessmentResult | null;

  const { data: result, isLoading } = useQuery({
    queryKey: ['assessment', id],
    queryFn: () => getAssessment(Number(id)),
    initialData: preloaded ?? undefined,
    enabled: !preloaded,
  });

  if (isLoading) {
    return (
      <div className="space-y-6">
        <SkeletonCard className="h-20" />
        <div className="grid md:grid-cols-3 gap-6">
          <SkeletonCard className="h-72" />
          <SkeletonCard className="h-72 md:col-span-2" />
        </div>
      </div>
    );
  }

  if (!result) return <p className="text-slate-400">Assessment not found.</p>;

  return (
    <div className="space-y-6">
      <SectionHeader
        title="Assessment Results & SHAP Explanation"
        subtitle={`Model version ${result.model_version} · Evaluated ${formatAssessmentDateTime(result.created_at)}`}
      />

      {/* Demo Prototype Notice */}
      <div className="rounded-xl border border-indigo-500/20 bg-indigo-500/5 px-4 py-3 text-xs text-indigo-300 flex items-center justify-between">
        <span>
          <strong className="text-white">Demonstration Notice:</strong> This credit score is evaluated by an algorithmic prototype for demonstration purposes and does not guarantee loan eligibility or constitute an official credit offer.
        </span>
        <span className="font-mono text-[10px] uppercase tracking-wider px-2.5 py-0.5 rounded bg-indigo-500/20 border border-indigo-500/30 text-indigo-200 shrink-0 ml-4">
          Demo Output
        </span>
      </div>

      <div className="grid md:grid-cols-3 gap-6">
        {/* Score Ring Card */}
        <div className="card p-6 flex flex-col items-center text-center relative overflow-hidden">
          <div className="absolute top-0 right-0 w-32 h-32 bg-indigo-600/10 rounded-full blur-2xl pointer-events-none" />
          <p className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-4">
            CredAI Score
          </p>
          <ScoreRing score={result.credit_score} risk={result.risk_level} size={150} />
          
          <div className="mt-6 w-full space-y-3 border-t border-white/[0.06] pt-4">
            <div className="flex justify-between items-center text-sm">
              <span className="text-slate-400">Risk Band</span>
              <RiskBadge risk={result.risk_level} />
            </div>
            <div className="flex justify-between items-center text-sm">
              <span className="text-slate-400">Model Default Prob.</span>
              <span className="font-semibold text-slate-200">
                {(result.default_probability * 100).toFixed(2)}%
              </span>
            </div>
          </div>
        </div>

        {/* Recommendation + Summary Table */}
        <div className="md:col-span-2 space-y-5">
          <RecommendationBox rec={result.recommendation} />

          <div className="card p-6">
            <h3 className="font-semibold text-white text-base mb-4 flex items-center gap-2">
              <Cpu size={18} className="text-indigo-400" /> Evaluation Summary
            </h3>
            <div className="space-y-2.5 divide-y divide-white/[0.04]">
              <div className="flex justify-between items-center text-sm pt-1">
                <span className="text-slate-400">Calculated Score</span>
                <span className="font-mono font-bold text-white text-base">{result.credit_score} / 850</span>
              </div>
              <div className="flex justify-between items-center text-sm pt-2.5">
                <span className="text-slate-400">Probability of Default</span>
                <span className="font-mono font-semibold text-slate-200">{(result.default_probability * 100).toFixed(3)}%</span>
              </div>
              <div className="flex justify-between items-center text-sm pt-2.5">
                <span className="text-slate-400">Recommendation Status</span>
                <RecoBadge rec={result.recommendation} />
              </div>
              <div className="flex justify-between items-center text-sm pt-2.5">
                <span className="text-slate-400">Pipeline Pipeline Engine</span>
                <span className="font-mono text-slate-400 text-xs">{result.model_version}</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* SHAP Explanation */}
      <div className="card p-6">
        <div className="mb-6">
          <h2 className="font-semibold text-white text-lg">SHAP Feature Influence Analysis</h2>
          <p className="text-xs text-slate-400 mt-1">
            SHapley Additive exPlanations quantify how each financial factor shifted your score relative to baseline applicant averages.
          </p>
        </div>
        {result.top_contributors && result.top_contributors.length > 0 ? (
          <ShapChart contributors={result.top_contributors} />
        ) : (
          <p className="text-sm text-slate-500">No feature attribution data recorded for this run.</p>
        )}
      </div>

      {/* Interactive What-If Counterfactual Simulator */}
      <WhatIfSimulator
        initialScore={result.credit_score}
        initialRisk={result.risk_level}
        initialDefaultProb={result.default_probability}
        initialRecommendation={result.recommendation}
      />

      {/* Disclaimer */}
      <div className="rounded-xl border border-white/[0.06] bg-slate-900/50 p-4 text-xs text-slate-500 flex items-start gap-3">
        <AlertTriangle size={16} className="text-amber-400 shrink-0 mt-0.5" />
        <span className="leading-relaxed">
          <strong className="text-slate-400">Prototype Disclaimer:</strong> The CredAI score is generated by an experimental federated XGBoost model. It is intended strictly for technology evaluation and does not constitute official credit bureau decisioning (CIBIL/FICO/Experian).
        </span>
      </div>
    </div>
  );
}
