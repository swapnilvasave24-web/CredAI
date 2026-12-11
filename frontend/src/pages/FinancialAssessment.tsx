import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle, Sparkles, Shield, CreditCard, Activity,
  UploadCloud, Trash2, CheckCircle2, FileText, BarChart3, Calculator
} from 'lucide-react';
import {
  submitAssessment, uploadUpiStatement, getUpiInsights, deleteUpiStatement,
  type UpiAnalyticsResponse
} from '../services/api';
import type { AssessmentInput } from '../types';
import { ErrorMessage, Spinner, SectionHeader } from '../components/UI';

const Field = ({ label, name, value, onChange, min = 0, max, step = 'any', help, suffix }: {
  label: string; name: string; value: number; onChange: (n: string, v: number) => void;
  min?: number; max?: number; step?: string; help?: string; suffix?: string;
}) => (
  <div>
    <div className="flex justify-between items-center mb-1">
      <label className="label mb-0">{label}</label>
      {suffix && <span className="text-xs text-indigo-400 font-mono font-medium">{value.toLocaleString('en-IN')} {suffix}</span>}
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
        {(value * 100).toFixed(0)}%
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

export default function FinancialAssessment() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  // Simplified Core Financial Profile + Credit Bureau + Previous Loan History
  const [core, setCore] = useState({
    monthly_income: 50000,
    requested_credit_amount: 300000,
    monthly_annuity: 10000,
    loan_tenure_months: 36,
    annual_interest_rate: 14,
    employment_years: 4,
    credit_score: 720, // mapped to ext_source_1/2/3
    bureau_loan_count: 1,
    bureau_overdue_ratio: 0.0,
    prev_application_count: 1,
    prev_approval_rate: 0.8,
    installment_late_ratio: 0.0,
    installment_avg_days_late: 0.0,
  });

  // Alternative Financial Data: 'upi' | 'manual'
  const [altMode, setAltMode] = useState<'upi' | 'manual'>('manual');
  const [upiData, setUpiData] = useState<UpiAnalyticsResponse | null>(null);
  const [upiUploading, setUpiUploading] = useState(false);
  const [upiError, setUpiError] = useState('');

  const [manualAlt, setManualAlt] = useState({
    syn_upi_txn_count_monthly: 25,
    syn_avg_txn_amount: 1000,
    monthly_savings_amount: 5000,
    syn_income_stability_score: 0.7,
    syn_utility_payment_reliability: 0.8,
  });

  const [consentGranted, setConsentGranted] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    getUpiInsights()
      .then((res) => {
        setUpiData(res);
        setAltMode('upi');
      })
      .catch(() => {});
  }, []);

  const setCoreField = (name: string, value: number) => setCore(f => ({ ...f, [name]: value }));
  const setManualField = (name: string, value: number) => setManualAlt(f => ({ ...f, [name]: value }));

  // Auto-calculated Loan Affordability
  const emiToIncome = core.monthly_income > 0 ? (core.monthly_annuity / core.monthly_income) * 100 : 0;
  const dtiRatio = core.monthly_income > 0 ? ((core.monthly_annuity + (core.requested_credit_amount / Math.max(1, core.loan_tenure_months))) / core.monthly_income) * 100 : 0;
  const disposableIncome = Math.max(0, core.monthly_income - core.monthly_annuity);

  const handleUpiUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUpiError('');
    setUpiUploading(true);
    try {
      const res = await uploadUpiStatement(file);
      setUpiData(res);
      setAltMode('upi');
    } catch (err: unknown) {
      const d = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setUpiError(typeof d === 'string' ? d : 'Failed to parse UPI PDF statement.');
    } finally {
      setUpiUploading(false);
      e.target.value = '';
    }
  };

  const handleDeleteUpi = async () => {
    await deleteUpiStatement();
    setUpiData(null);
    setUpiError('');
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    if (!consentGranted) {
      setError('Please provide explicit consent to process your financial data before generating an assessment.');
      return;
    }
    if (altMode === 'upi' && !upiData) {
      setError('Please upload a valid UPI PDF statement or switch to Manual Financial Information.');
      return;
    }

    setLoading(true);
    try {
      const extNorm = Math.max(0.05, Math.min(0.95, (core.credit_score - 300) / 600));
      const altFeatures = altMode === 'upi' && upiData
        ? upiData.derived_ml_features
        : {
            syn_upi_txn_count_monthly: manualAlt.syn_upi_txn_count_monthly,
            syn_avg_txn_amount: manualAlt.syn_avg_txn_amount,
            syn_txn_consistency: Math.min(1, manualAlt.syn_upi_txn_count_monthly / 30),
            syn_utility_payment_reliability: manualAlt.syn_utility_payment_reliability,
            syn_monthly_savings_rate: core.monthly_income > 0 ? Math.min(1, manualAlt.monthly_savings_amount / core.monthly_income) : 0,
            syn_income_stability_score: manualAlt.syn_income_stability_score,
          };

      const payload: AssessmentInput = {
        monthly_income: core.monthly_income,
        requested_credit_amount: core.requested_credit_amount,
        monthly_annuity: core.monthly_annuity,
        bureau_loan_count: core.bureau_loan_count,
        bureau_overdue_ratio: core.bureau_overdue_ratio,
        prev_application_count: core.prev_application_count,
        prev_approval_rate: core.prev_approval_rate,
        installment_late_ratio: core.installment_late_ratio,
        installment_avg_days_late: core.installment_avg_days_late,
        ext_source_1: extNorm,
        ext_source_2: extNorm,
        ext_source_3: extNorm,
        consent_granted: consentGranted,
        loan_tenure_months: core.loan_tenure_months,
        annual_interest_rate: core.annual_interest_rate / 100,
        ...altFeatures,
      };

      const result = await submitAssessment(payload);
      await queryClient.invalidateQueries({ queryKey: ['assessments'] });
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
        title="Credit Risk Assessment"
        subtitle="Streamlined financial profile, auto-calculated affordability, and alternative UPI data"
      />

      <form onSubmit={handleSubmit} className="space-y-6">
        {/* A. Core Financial Profile */}
        <div className="card p-6 space-y-5">
          <div className="flex items-center gap-2 border-b border-white/[0.06] pb-3">
            <CreditCard size={18} className="text-indigo-400" />
            <h2 className="font-semibold text-white text-base">A. Core Financial Profile</h2>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
            <Field label="Monthly Income (INR)" name="monthly_income" value={core.monthly_income} onChange={setCoreField} min={1000} suffix="INR" />
            <Field label="Requested Loan Amount (INR)" name="requested_credit_amount" value={core.requested_credit_amount} onChange={setCoreField} min={1000} suffix="INR" />
            <Field label="Existing Monthly EMI (INR)" name="monthly_annuity" value={core.monthly_annuity} onChange={setCoreField} min={0} suffix="INR" />
            <Field label="Loan Tenure (Months)" name="loan_tenure_months" value={core.loan_tenure_months} onChange={setCoreField} min={6} max={360} suffix="mo" />
            <Field label="Annual Interest Rate (%)" name="annual_interest_rate" value={core.annual_interest_rate} onChange={setCoreField} min={0} max={60} suffix="%" />
            <Field label="Employment Tenure (Years)" name="employment_years" value={core.employment_years} onChange={setCoreField} min={0} max={50} suffix="yrs" />
          </div>

          {/* C. Auto-Calculated Loan Affordability */}
          <div className="pt-3 border-t border-white/[0.06]">
            <div className="flex items-center gap-2 mb-3 text-xs font-semibold text-slate-300 uppercase tracking-wider">
              <Calculator size={14} className="text-indigo-400" />
              Auto-Calculated Loan Affordability
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <div className="rounded-xl bg-slate-900/70 border border-white/[0.06] p-3.5">
                <div className="text-xs text-slate-400">Debt-to-Income Ratio (DTI)</div>
                <div className="text-lg font-bold font-mono text-white mt-0.5">{dtiRatio.toFixed(1)}%</div>
              </div>
              <div className="rounded-xl bg-slate-900/70 border border-white/[0.06] p-3.5">
                <div className="text-xs text-slate-400">EMI-to-Income Ratio</div>
                <div className="text-lg font-bold font-mono text-white mt-0.5">{emiToIncome.toFixed(1)}%</div>
              </div>
              <div className="rounded-xl bg-slate-900/70 border border-white/[0.06] p-3.5">
                <div className="text-xs text-slate-400">Disposable Monthly Income</div>
                <div className="text-lg font-bold font-mono text-emerald-400 mt-0.5">₹{disposableIncome.toLocaleString('en-IN')}</div>
              </div>
            </div>
          </div>
        </div>

        {/* B & D. Credit Bureau & Previous Loan History */}
        <div className="card p-6 space-y-5">
          <div className="flex items-center gap-2 border-b border-white/[0.06] pb-3">
            <Shield size={18} className="text-emerald-400" />
            <h2 className="font-semibold text-white text-base">B. Credit Bureau & Previous Loan History</h2>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
            <Field label="Credit Score (300–900)" name="credit_score" value={core.credit_score} onChange={setCoreField} min={300} max={900} />
            <Field label="Number of Active Loans" name="bureau_loan_count" value={core.bureau_loan_count} onChange={setCoreField} min={0} max={30} />
            <Field label="Previous Loan Applications" name="prev_application_count" value={core.prev_application_count} onChange={setCoreField} min={0} max={30} />
            <RangeField label="Overdue Amount Ratio" name="bureau_overdue_ratio" value={core.bureau_overdue_ratio} onChange={setCoreField} />
            <RangeField label="Previous Approval Rate" name="prev_approval_rate" value={core.prev_approval_rate} onChange={setCoreField} />
            <RangeField label="Late Repayment Ratio" name="installment_late_ratio" value={core.installment_late_ratio} onChange={setCoreField} />
            <Field label="Average Days Past Due (DPD)" name="installment_avg_days_late" value={core.installment_avg_days_late} onChange={setCoreField} min={0} max={365} suffix="days" />
          </div>
        </div>

        {/* Alternative Financial Data */}
        <div className="card p-6 space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-white/[0.06] pb-3">
            <div className="flex items-center gap-2">
              <Activity size={18} className="text-purple-400" />
              <h2 className="font-semibold text-white text-base">Alternative Financial Data</h2>
            </div>
            <div className="grid grid-cols-2 gap-1 p-1 rounded-xl bg-slate-900 border border-white/[0.06]">
              <button
                type="button"
                onClick={() => setAltMode('upi')}
                className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition-colors ${
                  altMode === 'upi' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                1. Upload UPI Statement
              </button>
              <button
                type="button"
                onClick={() => setAltMode('manual')}
                className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition-colors ${
                  altMode === 'manual' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                2. Manual Entry
              </button>
            </div>
          </div>

          {altMode === 'upi' ? (
            <div className="space-y-4">
              <p className="text-xs text-slate-400">
                Upload your Google Pay / UPI PDF statement. We never ask for your UPI PIN, OTP, or banking passwords.
              </p>

              {!upiData ? (
                <label className="flex flex-col items-center justify-center border-2 border-dashed border-white/[0.12] rounded-2xl p-8 cursor-pointer hover:border-indigo-500/50 hover:bg-indigo-500/[0.03] transition-colors">
                  {upiUploading ? (
                    <div className="flex items-center gap-2 text-sm text-indigo-300">
                      <Spinner size={18} /> Extracting & categorizing UPI transactions…
                    </div>
                  ) : (
                    <>
                      <UploadCloud size={28} className="text-indigo-400 mb-2" />
                      <span className="text-sm font-semibold text-white">Click to upload Google Pay PDF statement</span>
                      <span className="text-xs text-slate-500 mt-1">PDF only · Max 10 MB · Selectable text required</span>
                    </>
                  )}
                  <input type="file" accept=".pdf,application/pdf" className="hidden" onChange={handleUpiUpload} disabled={upiUploading} />
                </label>
              ) : (
                <div className="rounded-xl border border-emerald-500/25 bg-emerald-500/5 p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex items-center gap-2.5">
                      <CheckCircle2 size={18} className="text-emerald-400" />
                      <div>
                        <div className="text-sm font-semibold text-white flex items-center gap-2">
                          <FileText size={14} className="text-slate-400" /> {upiData.filename}
                          <span className="px-2 py-0.5 rounded bg-indigo-500/20 text-indigo-300 text-[10px] font-bold">
                            {upiData.provider || 'Google Pay'}
                          </span>
                        </div>
                        <div className="text-xs text-slate-400 mt-0.5">
                          Extracted: <strong className="text-slate-200">{upiData.total_extracted ?? upiData.overview.total_transactions}</strong> ·
                          Parsed: <strong className="text-emerald-300">{upiData.successfully_parsed ?? upiData.overview.total_transactions}</strong> ·
                          Unrecognized: <strong className="text-amber-300">{upiData.unrecognized_count ?? 0}</strong> ·
                          Confidence: <strong className="text-indigo-300">{((upiData.parsing_confidence ?? 1) * 100).toFixed(0)}%</strong>
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => navigate('/upi-insights')}
                        className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold flex items-center gap-1.5"
                      >
                        <BarChart3 size={14} /> View UPI Financial Insights
                      </button>
                      <label className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-semibold cursor-pointer">
                        Replace
                        <input type="file" accept=".pdf,application/pdf" className="hidden" onChange={handleUpiUpload} disabled={upiUploading} />
                      </label>
                      <button
                        type="button"
                        onClick={handleDeleteUpi}
                        className="px-3 py-1.5 rounded-lg bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 text-xs font-semibold flex items-center gap-1"
                      >
                        <Trash2 size={14} /> Delete
                      </button>
                    </div>
                  </div>

                  {upiData.warnings && upiData.warnings.length > 0 && (
                    <div className="rounded-lg bg-amber-500/10 border border-amber-500/20 p-2.5 text-xs text-amber-200 space-y-1">
                      {upiData.warnings.map((w, idx) => <div key={idx}>• {w}</div>)}
                    </div>
                  )}

                  {upiData.transactions && upiData.transactions.length > 0 && (
                    <div className="pt-2 border-t border-white/[0.06]">
                      <div className="text-[11px] uppercase tracking-wider text-slate-400 font-semibold mb-2">
                        Transaction Preview (Latest {Math.min(5, upiData.transactions.length)})
                      </div>
                      <div className="space-y-1 text-xs">
                        {upiData.transactions.slice(0, 5).map((tx) => (
                          <div key={tx.id} className="flex items-center justify-between py-1 px-2 rounded bg-slate-900/50">
                            <span className="text-slate-400 w-24 shrink-0">{tx.date}</span>
                            <span className="text-slate-200 truncate flex-1 px-2">{tx.description}</span>
                            <span className={`font-mono font-semibold ${tx.type === 'CREDIT' ? 'text-emerald-400' : 'text-rose-400'}`}>
                              {tx.type === 'CREDIT' ? '+' : '-'}₹{tx.amount.toLocaleString('en-IN')}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
              {upiError && <ErrorMessage message={upiError} />}
            </div>
          ) : (
            <div className="space-y-4">
              <div className="rounded-xl bg-amber-500/5 border border-amber-500/20 p-3 flex items-start gap-2.5">
                <AlertTriangle size={16} className="text-amber-400 shrink-0 mt-0.5" />
                <p className="text-xs text-amber-200/80">
                  <strong>User-Provided (Unverified):</strong> These values are self-reported by you and are not represented as verified banking records.
                </p>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
                <Field label="Monthly UPI Transaction Count" name="syn_upi_txn_count_monthly" value={manualAlt.syn_upi_txn_count_monthly} onChange={setManualField} min={0} />
                <Field label="Average UPI Transaction Amount (INR)" name="syn_avg_txn_amount" value={manualAlt.syn_avg_txn_amount} onChange={setManualField} min={0} suffix="INR" />
                <Field label="Monthly Savings Amount (INR)" name="monthly_savings_amount" value={manualAlt.monthly_savings_amount} onChange={setManualField} min={0} suffix="INR" />
                <RangeField label="Monthly Income Stability" name="syn_income_stability_score" value={manualAlt.syn_income_stability_score} onChange={setManualField} />
                <RangeField label="Utility Payment Reliability" name="syn_utility_payment_reliability" value={manualAlt.syn_utility_payment_reliability} onChange={setManualField} />
              </div>
            </div>
          )}
        </div>

        {/* Explicit User Consent */}
        <label className="card p-4 flex items-start gap-3 cursor-pointer border-white/[0.06] hover:border-indigo-500/30 transition-colors">
          <input
            type="checkbox"
            checked={consentGranted}
            onChange={(e) => setConsentGranted(e.target.checked)}
            className="mt-1 h-4 w-4 rounded border-slate-600 bg-slate-900 accent-indigo-500"
          />
          <span className="text-xs text-slate-300 leading-relaxed">
            I explicitly consent to CredAI processing my self-declared financial profile and uploaded Google Pay statement (if provided) for credit risk assessment. I understand I can revoke consent at any time.
          </span>
        </label>

        {error && <ErrorMessage message={error} />}

        <div className="flex justify-end pt-2">
          <button
            type="submit"
            disabled={loading}
            className="btn-primary px-8 py-3.5 text-base flex items-center gap-2 shadow-lg shadow-indigo-900/40"
          >
            {loading ? <><Spinner size={18} /> Evaluating Risk…</> : <><Sparkles size={18} /> Generate Credit Risk Assessment</>}
          </button>
        </div>
      </form>
    </div>
  );
}
