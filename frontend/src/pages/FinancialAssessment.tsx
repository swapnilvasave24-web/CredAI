import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertTriangle, Sparkles, SlidersHorizontal, Shield, CreditCard, Activity } from 'lucide-react';
import { submitAssessment } from '../services/api';
import type { AssessmentInput } from '../types';
import { ErrorMessage, Spinner, SectionHeader } from '../components/UI';

const Field = ({ label, name, value, onChange, min = 0, max, step = 'any', help, suffix }: {
  label: string; name: string; value: number; onChange: (n: string, v: number) => void;
  min?: number; max?: number; step?: string; help?: string; suffix?: string;
}) => (
  <div>
    <div className="flex justify-between items-center mb-1">
      <label className="label mb-0">{label}</label>
      {suffix && <span className="text-xs text-indigo-400 font-mono font-medium">{value} {suffix}</span>}
    </div>
    <input type="number" className="input-field font-mono" value={value} min={min} max={max} step={step}
      onChange={e => onChange(name, parseFloat(e.target.value) || 0)} />
    {help && <p className="text-xs text-slate-500 mt-1">{help}</p>}
  </div>
);

const RangeField = ({ label, name, value, onChange, help }: {
  label: string; name: string; value: number; onChange: (n: string, v: number) => void; help?: string;
}) => (
  <div>
    <div className="flex justify-between items-center mb-1.5">
      <label className="label mb-0">{label}</label>
      <span className="text-xs text-indigo-300 font-mono font-bold bg-indigo-500/10 px-2 py-0.5 rounded border border-indigo-500/20">
        {(value * 100).toFixed(0)}% ({value.toFixed(2)})
      </span>
    </div>
    <input
      type="range" min="0" max="1" step="0.01" value={value}
      onChange={e => onChange(name, parseFloat(e.target.value))}
      className="w-full h-2 bg-slate-800 rounded-lg appearance-none cursor-pointer accent-indigo-500"
    />
    {help && <p className="text-xs text-slate-500 mt-1">{help}</p>}
  </div>
);

const defaults: AssessmentInput = {
  monthly_income: 50000, requested_credit_amount: 300000, monthly_annuity: 10000,
  bureau_loan_count: 1, bureau_overdue_ratio: 0.0, prev_application_count: 1,
  prev_approval_rate: 0.8, installment_late_ratio: 0.0, installment_avg_days_late: 0.0,
  ext_source_1: 0.6, ext_source_2: 0.6, ext_source_3: 0.6,
  syn_upi_txn_count_monthly: 25, syn_avg_txn_amount: 1000, syn_txn_consistency: 0.7,
  syn_utility_payment_reliability: 0.8, syn_monthly_savings_rate: 0.1, syn_income_stability_score: 0.7,
};

export default function FinancialAssessment() {
  const navigate = useNavigate();
  const [form, setForm] = useState<AssessmentInput>(defaults);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const set = (name: string, value: number) => setForm(f => ({ ...f, [name]: value }));

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(''); setLoading(true);
    try {
      const result = await submitAssessment(form);
      navigate(`/result/${result.id}`, { state: result });
    } catch (err: unknown) {
      const d = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setError(typeof d === 'string' ? d : 'Assessment failed. Please check your financial inputs.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <SectionHeader
        title="Financial Profile & Credit Assessment"
        subtitle="Provide your financial parameters for privacy-preserving score evaluation"
      />

      <div className="rounded-xl border border-white/[0.06] bg-slate-900/50 p-4 text-xs text-slate-400 flex items-start gap-3">
        <AlertTriangle size={16} className="text-amber-400 shrink-0 mt-0.5" />
        <span>
          <strong className="text-slate-300">Privacy Guarantee:</strong> Inputs are evaluated securely. Synthetic fields simulate alternative credit metrics (UPI, utility reliability) without storing raw banking credentials.
        </span>
      </div>

      <form onSubmit={handleSubmit} className="space-y-6">
        {/* Section 1: Core Financials */}
        <div className="card p-6 space-y-4">
          <div className="flex items-center gap-2 border-b border-white/[0.06] pb-3">
            <CreditCard size={18} className="text-indigo-400" />
            <h2 className="font-semibold text-white text-base">Core Financial Profile</h2>
          </div>
          <div className="grid md:grid-cols-3 gap-5">
            <Field label="Monthly Income" name="monthly_income" value={form.monthly_income} onChange={set} min={1000} help="Gross monthly earnings in ₹" suffix="₹" />
            <Field label="Requested Credit" name="requested_credit_amount" value={form.requested_credit_amount} onChange={set} min={1000} help="Target loan/credit limit" suffix="₹" />
            <Field label="Monthly Annuity (EMI)" name="monthly_annuity" value={form.monthly_annuity} onChange={set} min={0} help="Proposed monthly installment" suffix="₹" />
          </div>
        </div>

        {/* Section 2: Credit Bureau History */}
        <div className="card p-6 space-y-4">
          <div className="flex items-center gap-2 border-b border-white/[0.06] pb-3">
            <Shield size={18} className="text-indigo-400" />
            <h2 className="font-semibold text-white text-base">Credit Bureau Track Record</h2>
          </div>
          <div className="grid md:grid-cols-3 gap-5">
            <Field label="Bureau Loan Count" name="bureau_loan_count" value={form.bureau_loan_count} onChange={set} min={0} step="1" help="Active & historical loans" />
            <RangeField label="Bureau Overdue Ratio" name="bureau_overdue_ratio" value={form.bureau_overdue_ratio} onChange={set} help="0% = never overdue, 100% = all overdue" />
            <Field label="Prev Applications" name="prev_application_count" value={form.prev_application_count} onChange={set} min={0} step="1" />
            <RangeField label="Prev Approval Rate" name="prev_approval_rate" value={form.prev_approval_rate} onChange={set} help="Historical approval ratio" />
            <RangeField label="Installment Late Ratio" name="installment_late_ratio" value={form.installment_late_ratio} onChange={set} help="Fraction of late payments" />
            <Field label="Avg Days Late" name="installment_avg_days_late" value={form.installment_avg_days_late} onChange={set} min={0} help="Average days overdue" suffix="days" />
          </div>
        </div>

        {/* Section 3: External Scores */}
        <div className="card p-6 space-y-4">
          <div className="flex items-center gap-2 border-b border-white/[0.06] pb-3">
            <Activity size={18} className="text-indigo-400" />
            <div>
              <h2 className="font-semibold text-white text-base">External Credit Benchmarks</h2>
              <p className="text-xs text-slate-400">Normalized bureau signals (0.0 = low score, 1.0 = prime credit)</p>
            </div>
          </div>
          <div className="grid md:grid-cols-3 gap-5">
            <RangeField label="External Source 1" name="ext_source_1" value={form.ext_source_1} onChange={set} help="Primary bureau model" />
            <RangeField label="External Source 2" name="ext_source_2" value={form.ext_source_2} onChange={set} help="Secondary bureau model" />
            <RangeField label="External Source 3" name="ext_source_3" value={form.ext_source_3} onChange={set} help="Alternative score indicator" />
          </div>
        </div>

        {/* Section 4: Synthetic Alternative Data */}
        <div className="card p-6 space-y-4 border-indigo-500/20 relative overflow-hidden">
          <div className="flex items-center justify-between border-b border-white/[0.06] pb-3">
            <div className="flex items-center gap-2">
              <SlidersHorizontal size={18} className="text-indigo-400" />
              <h2 className="font-semibold text-white text-base">Alternative Financial Signals</h2>
            </div>
            <span className="text-[10px] uppercase font-bold tracking-wider px-2.5 py-1 rounded-full bg-indigo-500/10 text-indigo-300 border border-indigo-500/20">
              Synthetic Prototype Signal
            </span>
          </div>
          <div className="grid md:grid-cols-3 gap-5">
            <Field label="Monthly UPI Txn Count" name="syn_upi_txn_count_monthly" value={form.syn_upi_txn_count_monthly} onChange={set} min={0} step="1" />
            <Field label="Avg Txn Amount" name="syn_avg_txn_amount" value={form.syn_avg_txn_amount} onChange={set} min={0} suffix="₹" />
            <RangeField label="Transaction Consistency" name="syn_txn_consistency" value={form.syn_txn_consistency} onChange={set} help="Regularity of cash inflows" />
            <RangeField label="Utility Reliability" name="syn_utility_payment_reliability" value={form.syn_utility_payment_reliability} onChange={set} help="On-time bill payments" />
            <RangeField label="Monthly Savings Rate" name="syn_monthly_savings_rate" value={form.syn_monthly_savings_rate} onChange={set} help="Income saved monthly" />
            <RangeField label="Income Stability Score" name="syn_income_stability_score" value={form.syn_income_stability_score} onChange={set} help="Employment & revenue consistency" />
          </div>
        </div>

        {error && <ErrorMessage message={error} />}

        <div className="flex items-center gap-4 pt-2">
          <button type="submit" disabled={loading} className="btn-primary flex items-center justify-center gap-2 px-8 py-3 text-base">
            {loading ? <><Spinner size={18} /> Calculating CredAI Score…</> : <><Sparkles size={18} /> Run Credit Assessment</>}
          </button>
          <button type="button" className="btn-secondary py-3 px-6" onClick={() => setForm(defaults)}>
            Reset Defaults
          </button>
        </div>
      </form>
    </div>
  );
}
