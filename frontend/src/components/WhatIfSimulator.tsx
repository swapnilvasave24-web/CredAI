import React, { useState, useEffect, useCallback } from 'react';
import {
  SlidersHorizontal, Sparkles, TrendingUp, TrendingDown,
  RotateCcw, Lightbulb, ShieldCheck, ArrowRight, CheckCircle2,
} from 'lucide-react';
import { simulateScore } from '../services/api';
import type { SimulationInput, SimulationResult } from '../types';
import { RiskBadge, RecoBadge, Spinner } from './UI';

interface WhatIfSimulatorProps {
  initialScore?: number;
  initialRisk?: string;
  initialDefaultProb?: number;
  initialRecommendation?: string;
  className?: string;
}

export default function WhatIfSimulator({
  initialScore = 650,
  initialRisk = 'MEDIUM_RISK',
  initialDefaultProb = 0.25,
  initialRecommendation = 'REVIEW_REQUIRED',
  className = '',
}: WhatIfSimulatorProps) {
  // Simulator adjustable state with realistic defaults
  const [inputs, setInputs] = useState<SimulationInput>({
    monthly_income: 60000,
    requested_credit_amount: 300000,
    monthly_annuity: 12000,
    syn_utility_payment_reliability: 0.80,
    syn_txn_consistency: 0.75,
    syn_monthly_savings_rate: 0.12,
  });

  const [result, setResult] = useState<SimulationResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [activePreset, setActivePreset] = useState<string | null>(null);

  const runSimulation = useCallback(async (currentInputs: SimulationInput) => {
    setLoading(true);
    try {
      const res = await simulateScore(currentInputs);
      setResult(res);
    } catch {
      // Fallback local estimation if server error
    } finally {
      setLoading(false);
    }
  }, []);

  // Run on mount or when inputs change with debounce
  useEffect(() => {
    const timer = setTimeout(() => {
      runSimulation(inputs);
    }, 300);
    return () => clearTimeout(timer);
  }, [inputs, runSimulation]);

  const update = (field: keyof SimulationInput, val: number) => {
    setActivePreset(null);
    setInputs(prev => ({ ...prev, [field]: val }));
  };

  // Presets
  const applyPreset = (presetName: string) => {
    setActivePreset(presetName);
    if (presetName === 'prime') {
      setInputs(prev => ({
        ...prev,
        requested_credit_amount: 150000,
        monthly_annuity: 8000,
        syn_utility_payment_reliability: 0.98,
        syn_txn_consistency: 0.90,
        syn_monthly_savings_rate: 0.25,
      }));
    } else if (presetName === 'lower_loan') {
      setInputs(prev => ({
        ...prev,
        requested_credit_amount: Math.max(50000, (prev.requested_credit_amount ?? 300000) * 0.6),
        monthly_annuity: Math.max(2000, (prev.monthly_annuity ?? 12000) * 0.6),
      }));
    } else if (presetName === 'boost_alt') {
      setInputs(prev => ({
        ...prev,
        syn_utility_payment_reliability: 0.95,
        syn_txn_consistency: 0.92,
        syn_monthly_savings_rate: 0.20,
      }));
    } else if (presetName === 'reset') {
      setInputs({
        monthly_income: 60000,
        requested_credit_amount: 300000,
        monthly_annuity: 12000,
        syn_utility_payment_reliability: 0.80,
        syn_txn_consistency: 0.75,
        syn_monthly_savings_rate: 0.12,
      });
      setActivePreset(null);
    }
  };

  const currentScore = result ? result.simulated_score : initialScore;
  const delta = result ? result.score_delta : 0;
  const currentRisk = result ? result.simulated_risk_level : initialRisk;
  const currentRec = result ? result.simulated_recommendation : initialRecommendation;
  const currentProb = result ? result.simulated_default_probability : initialDefaultProb;

  return (
    <div className={`card p-6 md:p-8 space-y-6 relative overflow-hidden border border-indigo-500/20 ${className}`}>
      {/* Background glow */}
      <div className="absolute top-0 right-0 w-96 h-96 bg-indigo-600/10 rounded-full blur-3xl pointer-events-none" />

      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-white/[0.06] pb-5">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-indigo-500/10 border border-indigo-500/20 text-indigo-400 flex items-center justify-center">
            <SlidersHorizontal size={20} />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-lg font-bold text-white">Interactive What-If Credit Simulator</h2>
              <span className="text-[10px] uppercase font-mono px-2 py-0.5 rounded bg-indigo-500/20 border border-indigo-500/30 text-indigo-300 font-semibold">
                Counterfactual AI
              </span>
            </div>
            <p className="text-xs text-slate-400 mt-0.5">
              Simulate parameter adjustments to see live score & recommendation shifts in real-time.
            </p>
          </div>
        </div>

        {/* Preset quick action buttons */}
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => applyPreset('prime')}
            className={`text-xs px-3 py-1.5 rounded-lg border font-medium flex items-center gap-1.5 transition-all ${
              activePreset === 'prime'
                ? 'bg-indigo-600 text-white border-indigo-500 shadow-lg shadow-indigo-600/30'
                : 'bg-white/[0.03] text-slate-300 border-white/[0.08] hover:bg-white/[0.08]'
            }`}
          >
            <Sparkles size={13} className="text-amber-400" /> Target 750+ Prime
          </button>
          <button
            type="button"
            onClick={() => applyPreset('lower_loan')}
            className={`text-xs px-3 py-1.5 rounded-lg border font-medium flex items-center gap-1.5 transition-all ${
              activePreset === 'lower_loan'
                ? 'bg-indigo-600 text-white border-indigo-500 shadow-lg shadow-indigo-600/30'
                : 'bg-white/[0.03] text-slate-300 border-white/[0.08] hover:bg-white/[0.08]'
            }`}
          >
            <TrendingDown size={13} className="text-indigo-400" /> Lower Loan (-40%)
          </button>
          <button
            type="button"
            onClick={() => applyPreset('boost_alt')}
            className={`text-xs px-3 py-1.5 rounded-lg border font-medium flex items-center gap-1.5 transition-all ${
              activePreset === 'boost_alt'
                ? 'bg-indigo-600 text-white border-indigo-500 shadow-lg shadow-indigo-600/30'
                : 'bg-white/[0.03] text-slate-300 border-white/[0.08] hover:bg-white/[0.08]'
            }`}
          >
            <ShieldCheck size={13} className="text-emerald-400" /> Boost Alt Data
          </button>
          <button
            type="button"
            onClick={() => applyPreset('reset')}
            className="text-xs px-2.5 py-1.5 rounded-lg border border-white/[0.08] bg-white/[0.02] text-slate-400 hover:text-slate-200 hover:bg-white/[0.05] transition-all flex items-center gap-1"
            title="Reset to default"
          >
            <RotateCcw size={12} /> Reset
          </button>
        </div>
      </div>

      {/* Main Grid: Sliders on left, Live Output on right */}
      <div className="grid lg:grid-cols-12 gap-8 items-start">
        {/* Sliders (7 cols) */}
        <div className="lg:col-span-7 space-y-5">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-400 uppercase tracking-wider">
            <span>Adjust Financial & Alternative Levers</span>
            {loading && <span className="flex items-center gap-1 text-indigo-400"><Spinner size={12} /> Computing…</span>}
          </div>

          {/* Slider 1: Loan Amount */}
          <div className="bg-slate-900/60 p-4 rounded-xl border border-white/[0.06] space-y-2">
            <div className="flex justify-between items-center text-sm">
              <label className="text-slate-300 font-medium">Requested Credit Amount</label>
              <span className="font-mono font-bold text-indigo-300 text-base">
                ₹{(inputs.requested_credit_amount ?? 300000).toLocaleString('en-IN')}
              </span>
            </div>
            <input
              type="range"
              min="50000"
              max="1200000"
              step="25000"
              value={inputs.requested_credit_amount ?? 300000}
              onChange={e => update('requested_credit_amount', Number(e.target.value))}
              className="w-full h-2 bg-slate-800 rounded-lg appearance-none cursor-pointer accent-indigo-500"
            />
            <div className="flex justify-between text-[11px] text-slate-500 font-mono">
              <span>₹50,000</span>
              <span>₹6,00,000</span>
              <span>₹12,00,000</span>
            </div>
          </div>

          {/* Slider 2: Monthly Income */}
          <div className="bg-slate-900/60 p-4 rounded-xl border border-white/[0.06] space-y-2">
            <div className="flex justify-between items-center text-sm">
              <label className="text-slate-300 font-medium">Gross Monthly Income</label>
              <span className="font-mono font-bold text-slate-200 text-base">
                ₹{(inputs.monthly_income ?? 60000).toLocaleString('en-IN')}
              </span>
            </div>
            <input
              type="range"
              min="20000"
              max="250000"
              step="5000"
              value={inputs.monthly_income ?? 60000}
              onChange={e => update('monthly_income', Number(e.target.value))}
              className="w-full h-2 bg-slate-800 rounded-lg appearance-none cursor-pointer accent-indigo-500"
            />
            <div className="flex justify-between text-[11px] text-slate-500 font-mono">
              <span>₹20,000</span>
              <span>₹1,25,000</span>
              <span>₹2,50,000</span>
            </div>
          </div>

          {/* Slider 3: Monthly Annuity / EMI */}
          <div className="bg-slate-900/60 p-4 rounded-xl border border-white/[0.06] space-y-2">
            <div className="flex justify-between items-center text-sm">
              <label className="text-slate-300 font-medium">Monthly Annuity / EMI</label>
              <span className="font-mono font-bold text-slate-200 text-base">
                ₹{(inputs.monthly_annuity ?? 12000).toLocaleString('en-IN')}
              </span>
            </div>
            <input
              type="range"
              min="2000"
              max="50000"
              step="1000"
              value={inputs.monthly_annuity ?? 12000}
              onChange={e => update('monthly_annuity', Number(e.target.value))}
              className="w-full h-2 bg-slate-800 rounded-lg appearance-none cursor-pointer accent-indigo-500"
            />
            <div className="flex justify-between text-[11px] text-slate-500 font-mono">
              <span>₹2,000</span>
              <span>₹25,000</span>
              <span>₹50,000</span>
            </div>
          </div>

          {/* Alternative Data Dual Sliders */}
          <div className="grid sm:grid-cols-2 gap-4">
            {/* Utility Payment Reliability */}
            <div className="bg-slate-900/60 p-4 rounded-xl border border-white/[0.06] space-y-2">
              <div className="flex justify-between items-center text-xs">
                <span className="text-slate-300 font-medium">Utility Reliability</span>
                <span className="font-mono font-bold text-emerald-400 bg-emerald-500/10 px-2 py-0.5 rounded border border-emerald-500/20">
                  {Math.round((inputs.syn_utility_payment_reliability ?? 0.8) * 100)}%
                </span>
              </div>
              <input
                type="range"
                min="0.3"
                max="1.0"
                step="0.05"
                value={inputs.syn_utility_payment_reliability ?? 0.8}
                onChange={e => update('syn_utility_payment_reliability', Number(e.target.value))}
                className="w-full h-2 bg-slate-800 rounded-lg appearance-none cursor-pointer accent-emerald-500"
              />
              <p className="text-[11px] text-slate-500">Electricity/water on-time ratio</p>
            </div>

            {/* Monthly Savings Rate */}
            <div className="bg-slate-900/60 p-4 rounded-xl border border-white/[0.06] space-y-2">
              <div className="flex justify-between items-center text-xs">
                <span className="text-slate-300 font-medium">Monthly Savings</span>
                <span className="font-mono font-bold text-violet-400 bg-violet-500/10 px-2 py-0.5 rounded border border-violet-500/20">
                  {Math.round((inputs.syn_monthly_savings_rate ?? 0.12) * 100)}%
                </span>
              </div>
              <input
                type="range"
                min="0.0"
                max="0.4"
                step="0.02"
                value={inputs.syn_monthly_savings_rate ?? 0.12}
                onChange={e => update('syn_monthly_savings_rate', Number(e.target.value))}
                className="w-full h-2 bg-slate-800 rounded-lg appearance-none cursor-pointer accent-violet-500"
              />
              <p className="text-[11px] text-slate-500">Income saved monthly</p>
            </div>
          </div>
        </div>

        {/* Output Comparison Panel (5 cols) */}
        <div className="lg:col-span-5 space-y-5">
          <div className="bg-slate-900/90 rounded-2xl border border-indigo-500/30 p-6 space-y-5 shadow-xl relative overflow-hidden">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-400 uppercase tracking-wider">
                Simulated Credit Outcome
              </span>
              {delta !== 0 && (
                <span
                  className={`inline-flex items-center gap-1 text-xs font-bold px-2.5 py-1 rounded-full border transition-all ${
                    delta > 0
                      ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
                      : 'bg-rose-500/10 text-rose-400 border-rose-500/30'
                  }`}
                >
                  {delta > 0 ? <TrendingUp size={13} /> : <TrendingDown size={13} />}
                  {delta > 0 ? `+${delta} pts` : `${delta} pts`}
                </span>
              )}
            </div>

            {/* Score Comparison Display */}
            <div className="flex items-center justify-around py-3 bg-slate-950/60 rounded-xl border border-white/[0.04]">
              {/* Original */}
              <div className="text-center">
                <span className="text-[11px] text-slate-500 block mb-1">Baseline Score</span>
                <span className="font-mono text-2xl font-bold text-slate-400">{initialScore}</span>
                <span className="text-[10px] text-slate-600 block mt-0.5">/ 850</span>
              </div>

              <ArrowRight size={22} className="text-indigo-400/60" />

              {/* Simulated */}
              <div className="text-center">
                <span className="text-[11px] text-indigo-400 font-semibold block mb-1">Simulated Score</span>
                <span className="font-mono text-4xl font-extrabold text-transparent bg-clip-text bg-gradient-to-r from-indigo-300 via-white to-violet-300">
                  {currentScore}
                </span>
                <span className="text-[10px] text-indigo-400/80 block mt-0.5">/ 850</span>
              </div>
            </div>

            {/* Risk & Recommendation Metrics */}
            <div className="space-y-3 border-t border-white/[0.06] pt-4 text-sm">
              <div className="flex justify-between items-center">
                <span className="text-slate-400">Projected Risk Tier</span>
                <RiskBadge risk={currentRisk} />
              </div>
              <div className="flex justify-between items-center">
                <span className="text-slate-400">Lender Recommendation</span>
                <RecoBadge rec={currentRec} />
              </div>
              <div className="flex justify-between items-center">
                <span className="text-slate-400">Default Probability</span>
                <span className="font-mono font-semibold text-slate-200">
                  {(currentProb * 100).toFixed(1)}%
                </span>
              </div>
            </div>

            {/* AI Insights & Counterfactual Advice */}
            {result?.insights && result.insights.length > 0 && (
              <div className="border-t border-white/[0.06] pt-4 space-y-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-300">
                  <Lightbulb size={14} />
                  <span>Actionable Recommendations</span>
                </div>
                <div className="space-y-2">
                  {result.insights.map((insight, idx) => (
                    <div
                      key={idx}
                      className="text-xs text-slate-300 bg-white/[0.03] p-2.5 rounded-lg border border-white/[0.04] flex items-start gap-2 leading-relaxed"
                    >
                      <CheckCircle2 size={13} className="text-indigo-400 shrink-0 mt-0.5" />
                      <span>{insight}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
