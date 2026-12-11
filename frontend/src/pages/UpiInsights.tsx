import { useState, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  ResponsiveContainer, BarChart, Bar, AreaChart, Area, PieChart, Pie,
  Cell, XAxis, YAxis, Tooltip, CartesianGrid, Legend, ReferenceLine
} from 'recharts';
import {
  ArrowLeft, UploadCloud, Search, Trash2, TrendingUp,
  Activity, Wallet, CreditCard, Sparkles, ShieldCheck, AlertTriangle, CheckCircle2
} from 'lucide-react';
import { getUpiInsights, deleteUpiStatement } from '../services/api';
import { SectionHeader, Spinner } from '../components/UI';

const fmtInr = (n: number) => `₹${n.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
const fmtAxisInr = (v: number) => {
  if (v === 0) return '₹0';
  if (Math.abs(v) >= 100000) return `₹${(v / 100000).toFixed(1)}L`;
  if (Math.abs(v) >= 1000) return `₹${(v / 1000).toFixed(0)}k`;
  return `₹${v}`;
};

const ChartTooltip = ({ active, payload, label, isCurrency = true }: {
  active?: boolean;
  payload?: Array<{ name: string; value: number; color: string }>;
  label?: string;
  isCurrency?: boolean;
}) => {
  if (!active || !payload || payload.length === 0) return null;
  return (
    <div className="rounded-xl bg-slate-950/95 border border-purple-500/30 px-3.5 py-2.5 shadow-2xl backdrop-blur-md text-xs">
      {label && <div className="font-semibold text-slate-300 mb-1.5">{label}</div>}
      <div className="space-y-1">
        {payload.map((entry, idx) => (
          <div key={idx} className="flex items-center justify-between gap-4">
            <span className="flex items-center gap-1.5 text-slate-300">
              <span className="w-2 h-2 rounded-full" style={{ backgroundColor: entry.color }} />
              {entry.name}
            </span>
            <span className="font-mono font-bold text-white">
              {isCurrency ? fmtInr(Number(entry.value || 0)) : entry.value}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
};

const KpiCard = ({ label, value, sub, accent }: {
  label: string; value: string | number; sub: string; accent: string;
}) => (
  <div className="card p-5 flex flex-col justify-between gap-2 border-white/[0.06] hover:border-purple-500/30 transition-colors">
    <div className="text-xs font-medium text-slate-400 leading-snug">{label}</div>
    <div className={`text-xl sm:text-2xl font-bold font-mono tracking-tight break-words ${accent}`}>
      {value}
    </div>
    <div className="text-[11px] text-slate-500 leading-snug">{sub}</div>
  </div>
);

export default function UpiInsights() {
  const navigate = useNavigate();
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['upi-insights'],
    queryFn: getUpiInsights,
    retry: false,
  });

  const [search, setSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState('ALL');
  const [dateFilter, setDateFilter] = useState('');
  const [page, setPage] = useState(1);
  const pageSize = 10;

  const filteredTx = useMemo(() => {
    if (!data?.transactions) return [];
    return data.transactions.filter((t) => {
      if (typeFilter !== 'ALL' && t.type !== typeFilter) return false;
      if (dateFilter && !t.date.startsWith(dateFilter)) return false;
      if (search && !t.description.toLowerCase().includes(search.toLowerCase())) return false;
      return true;
    });
  }, [data, search, typeFilter, dateFilter]);

  const totalPages = Math.max(1, Math.ceil(filteredTx.length / pageSize));
  const pagedTx = filteredTx.slice((page - 1) * pageSize, page * pageSize);

  const handleDelete = async () => {
    await deleteUpiStatement();
    refetch();
    navigate('/assessment');
  };

  if (isLoading) {
    return (
      <div className="flex flex-col items-center justify-center py-28 text-slate-400 gap-3">
        <Spinner size={24} />
        <span className="text-sm">Loading Google Pay financial analytics…</span>
      </div>
    );
  }

  if (isError || !data) {
    return (
      <div className="card p-12 text-center space-y-4 max-w-lg mx-auto mt-10 border-purple-500/20">
        <div className="w-14 h-14 rounded-2xl bg-purple-500/10 border border-purple-500/20 flex items-center justify-center mx-auto">
          <UploadCloud size={28} className="text-purple-400" />
        </div>
        <h2 className="text-xl font-bold text-white">No Valid UPI Statement Found</h2>
        <p className="text-sm text-slate-400 leading-relaxed">
          UPI Financial Insights is generated exclusively from your validated Google Pay PDF statement. Upload a statement in Credit Assessment to unlock this dashboard.
        </p>
        <button
          onClick={() => navigate('/assessment')}
          className="btn-primary px-6 py-2.5 text-sm inline-flex items-center gap-2"
        >
          <ArrowLeft size={16} /> Go to Credit Assessment
        </button>
      </div>
    );
  }

  const ov = data.overview;
  const avgPerMonth = (ov.total_transactions / Math.max(1, ov.months_covered)).toFixed(1);
  const confidencePct = ((data.parsing_confidence ?? 1) * 100).toFixed(0);
  const isSingleMonth = ov.months_covered <= 1;

  return (
    <div className="space-y-6 pb-8">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <SectionHeader
          title="UPI Financial Insights"
          subtitle={`${data.provider || 'Google Pay'} · ${data.filename} · ${ov.months_covered} month(s) covered`}
        />
        <div className="flex items-center gap-2.5">
          <button
            onClick={() => navigate('/assessment')}
            className="px-3.5 py-2 rounded-xl bg-slate-800/90 hover:bg-slate-700 text-slate-200 text-xs font-semibold flex items-center gap-1.5 border border-white/[0.06] transition-colors"
          >
            <ArrowLeft size={14} /> Back to Assessment
          </button>
          <button
            onClick={handleDelete}
            className="px-3.5 py-2 rounded-xl bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 text-xs font-semibold flex items-center gap-1.5 border border-rose-500/20 transition-colors"
          >
            <Trash2 size={14} /> Delete Statement
          </button>
        </div>
      </div>

      {/* Extraction & Reconciliation Status */}
      <div className="card p-4 border-purple-500/20 bg-gradient-to-r from-purple-500/[0.06] to-indigo-500/[0.04] space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
          <div className="flex items-center gap-2 text-slate-200">
            <ShieldCheck size={16} className="text-purple-400" />
            <span className="font-semibold">Validated Statement Extraction:</span>
            <span className="px-2 py-0.5 rounded-md bg-purple-500/20 text-purple-300 font-semibold">
              {data.provider || 'Google Pay'}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-4 text-slate-300">
            <span className="flex items-center gap-1">
              <CheckCircle2 size={13} className="text-emerald-400" />
              Parsed: <strong className="text-white">{data.successfully_parsed ?? ov.total_transactions}</strong>
            </span>
            <span>
              Unrecognized: <strong className="text-amber-300">{data.unrecognized_count ?? 0}</strong>
            </span>
            <span>
              Confidence: <strong className="text-purple-300">{confidencePct}%</strong>
            </span>
          </div>
        </div>
        {data.warnings && data.warnings.length > 0 && (
          <div className="flex items-start gap-2 pt-2 border-t border-white/[0.06] text-xs text-amber-200/90">
            <AlertTriangle size={14} className="text-amber-400 shrink-0 mt-0.5" />
            <div className="space-y-0.5">
              {data.warnings.map((w, i) => <div key={i}>{w}</div>)}
            </div>
          </div>
        )}
      </div>

      {/* A. Financial Overview Cards (No truncation) */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        <KpiCard
          label="Total Valid Transactions"
          value={ov.total_transactions}
          sub={`Extracted across ${ov.months_covered} month(s)`}
          accent="text-indigo-300"
        />
        <KpiCard
          label="Total Money Received"
          value={fmtInr(ov.total_received)}
          sub="Sum of validated CREDIT records"
          accent="text-emerald-400"
        />
        <KpiCard
          label="Total Money Spent"
          value={fmtInr(ov.total_spent)}
          sub="Sum of validated DEBIT records"
          accent="text-rose-400"
        />
        <KpiCard
          label="Average Transaction Amount"
          value={fmtInr(ov.avg_transaction_amount)}
          sub="Mean across all valid transactions"
          accent="text-purple-300"
        />
        <KpiCard
          label="Average Transactions Per Month"
          value={avgPerMonth}
          sub={`${ov.total_transactions} txns ÷ ${ov.months_covered} month(s) covered`}
          accent="text-amber-300"
        />
        <KpiCard
          label="Net Cash Flow"
          value={fmtInr(ov.net_cash_flow)}
          sub="Total Received − Total Spent"
          accent={ov.net_cash_flow >= 0 ? 'text-emerald-400' : 'text-rose-400'}
        />
      </div>

      {isSingleMonth && (
        <div className="rounded-xl bg-slate-900/70 border border-white/[0.06] px-4 py-2.5 text-xs text-slate-400">
          Single-month statement detected ({data.monthly_series[0]?.month}). Multi-month trend comparison will appear when statements spanning 2 or more months are uploaded.
        </div>
      )}

      {/* B. Clean, Readable Visualizations */}
      <div className="grid lg:grid-cols-2 gap-6">
        {/* 1. Monthly Money Received vs Spent */}
        <div className="card p-6 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white flex items-center gap-2">
              <TrendingUp size={16} className="text-purple-400" /> Monthly Money Received vs Spent
            </h3>
            <span className="text-[11px] text-slate-500">INR (₹)</span>
          </div>
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.monthly_series} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" vertical={false} />
                <XAxis dataKey="month" stroke="#94a3b8" fontSize={11} tickMargin={8} />
                <YAxis stroke="#94a3b8" fontSize={11} width={64} tickFormatter={fmtAxisInr} />
                <Tooltip content={<ChartTooltip />} />
                <Legend wrapperStyle={{ fontSize: 12, paddingTop: 8 }} />
                <Bar dataKey="income" name="Received (Credit)" fill="#10b981" radius={[6, 6, 0, 0]} maxBarSize={42} />
                <Bar dataKey="expenses" name="Spent (Debit)" fill="#8b5cf6" radius={[6, 6, 0, 0]} maxBarSize={42} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* 2. Monthly Transaction Count (Area Chart) */}
        <div className="card p-6 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white flex items-center gap-2">
              <Activity size={16} className="text-purple-400" /> Monthly Transaction Activity
            </h3>
            <span className="text-[11px] text-slate-500">Count</span>
          </div>
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={data.monthly_series} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                <defs>
                  <linearGradient id="txCountGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#a855f7" stopOpacity={0.4} />
                    <stop offset="95%" stopColor="#a855f7" stopOpacity={0.02} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" vertical={false} />
                <XAxis dataKey="month" stroke="#94a3b8" fontSize={11} tickMargin={8} />
                <YAxis stroke="#94a3b8" fontSize={11} width={44} allowDecimals={false} />
                <Tooltip content={<ChartTooltip isCurrency={false} />} />
                <Area type="monotone" dataKey="tx_count" name="Transactions" stroke="#a855f7" strokeWidth={2.5} fill="url(#txCountGrad)" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* 3. Monthly Net Cash Flow (with zero baseline) */}
        <div className="card p-6 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white flex items-center gap-2">
              <Wallet size={16} className="text-emerald-400" /> Monthly Net Cash Flow
            </h3>
            <span className="text-[11px] text-slate-500">INR (₹)</span>
          </div>
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.monthly_series} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" vertical={false} />
                <XAxis dataKey="month" stroke="#94a3b8" fontSize={11} tickMargin={8} />
                <YAxis stroke="#94a3b8" fontSize={11} width={64} tickFormatter={fmtAxisInr} />
                <ReferenceLine y={0} stroke="#64748b" strokeWidth={1.5} />
                <Tooltip content={<ChartTooltip />} />
                <Bar dataKey="net_cash_flow" name="Net Cash Flow" radius={[6, 6, 0, 0]} maxBarSize={48}>
                  {data.monthly_series.map((m, idx) => (
                    <Cell key={idx} fill={m.net_cash_flow >= 0 ? '#10b981' : '#f43f5e'} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* 4. Credit vs Debit Share (Donut Chart) */}
        <div className="card p-6 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white flex items-center gap-2">
              <CreditCard size={16} className="text-purple-400" /> Received (Credit) vs Spent (Debit)
            </h3>
            <span className="text-[11px] text-slate-500">Total volume (INR)</span>
          </div>
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={data.type_breakdown}
                  dataKey="amount"
                  nameKey="type"
                  cx="50%"
                  cy="46%"
                  innerRadius={58}
                  outerRadius={92}
                  paddingAngle={4}
                  stroke="none"
                >
                  {data.type_breakdown.map((entry, idx) => (
                    <Cell key={idx} fill={entry.type === 'CREDIT' ? '#10b981' : '#8b5cf6'} />
                  ))}
                </Pie>
                <Tooltip content={<ChartTooltip />} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* D. Financial Behavior Insights */}
      <div className="card p-6 space-y-4">
        <h3 className="text-sm font-semibold text-white flex items-center gap-2">
          <Sparkles size={16} className="text-purple-400" /> Financial Behavior Insights
        </h3>
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {Object.entries(data.insights).map(([k, v]) => (
            <div key={k} className="rounded-xl bg-slate-900/70 border border-white/[0.06] p-4 hover:border-purple-500/30 transition-colors">
              <div className="text-[11px] uppercase tracking-wider text-purple-300 font-semibold">
                {k.replace(/_/g, ' ')}
              </div>
              <div className="text-xs text-slate-200 mt-1.5 leading-relaxed">{v}</div>
            </div>
          ))}
        </div>
      </div>

      {/* C. Transaction History Table (Verified fields only) */}
      <div className="card overflow-hidden">
        <div className="p-5 border-b border-white/[0.06] flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-white">Transaction History</h3>
            <p className="text-xs text-slate-400">{filteredTx.length} matching record(s)</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
              <input
                type="text"
                placeholder="Search description…"
                value={search}
                onChange={(e) => { setSearch(e.target.value); setPage(1); }}
                className="input-field pl-8 py-1.5 text-xs w-44"
              />
            </div>
            <select
              value={typeFilter}
              onChange={(e) => { setTypeFilter(e.target.value); setPage(1); }}
              className="input-field py-1.5 text-xs w-28"
            >
              <option value="ALL">All Types</option>
              <option value="CREDIT">Credit</option>
              <option value="DEBIT">Debit</option>
            </select>
            <input
              type="month"
              value={dateFilter}
              onChange={(e) => { setDateFilter(e.target.value); setPage(1); }}
              className="input-field py-1.5 text-xs w-36"
            />
          </div>
        </div>

        {pagedTx.length === 0 ? (
          <div className="p-10 text-center text-xs text-slate-400">
            No transactions match your current filters.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-900/80 text-slate-400 uppercase tracking-wider border-b border-white/[0.06]">
                <tr>
                  <th className="px-4 py-3">Date</th>
                  <th className="px-4 py-3">Description</th>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3 text-right">Amount (INR)</th>
                  <th className="px-4 py-3">Payment Mode</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.04]">
                {pagedTx.map((t) => (
                  <tr key={t.id} className="hover:bg-white/[0.02] transition-colors">
                    <td className="px-4 py-3 text-slate-400 whitespace-nowrap font-mono">{t.date}</td>
                    <td className="px-4 py-3 text-slate-200 max-w-md">{t.description}</td>
                    <td className="px-4 py-3">
                      <span className={`px-2 py-0.5 rounded-md text-[10px] font-bold ${
                        t.type === 'CREDIT' ? 'bg-emerald-500/15 text-emerald-300' : 'bg-rose-500/15 text-rose-300'
                      }`}>
                        {t.type}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right font-mono font-semibold text-white whitespace-nowrap">
                      {fmtInr(t.amount)}
                    </td>
                    <td className="px-4 py-3 text-slate-400 whitespace-nowrap">{t.payment_mode}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {totalPages > 1 && (
          <div className="px-5 py-3 border-t border-white/[0.06] flex items-center justify-between text-xs text-slate-400">
            <span>Page {page} of {totalPages}</span>
            <div className="flex gap-2">
              <button
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-40 transition-colors"
              >
                Previous
              </button>
              <button
                disabled={page >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-40 transition-colors"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
