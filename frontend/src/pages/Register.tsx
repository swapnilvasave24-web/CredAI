import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ShieldCheck, Eye, EyeOff } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { ErrorMessage, Spinner } from '../components/UI';

type RegisterRole = 'APPLICANT' | 'INSTITUTION' | 'ADMIN';

const ROLE_DEMOS: Record<RegisterRole, { label: string; email: string }[]> = {
  APPLICANT: [
    { label: 'Demo Applicant', email: 'applicant@demo.credai.app' },
  ],
  INSTITUTION: [
    { label: 'Bank A', email: 'banka@demo.credai.app' },
    { label: 'Bank B', email: 'bankb@demo.credai.app' },
    { label: 'FinTech C', email: 'fintechc@demo.credai.app' },
  ],
  ADMIN: [
    { label: 'Platform Admin', email: 'admin@demo.credai.app' },
  ],
};

export default function Register() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const [roleTab, setRoleTab] = useState<RegisterRole>('APPLICANT');
  const [form, setForm] = useState({ name: '', email: '', password: '', confirm: '' });
  const [showPw, setShowPw] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm(f => ({ ...f, [k]: e.target.value }));

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (form.password !== form.confirm) { setError('Passwords do not match.'); return; }
    setError(''); setLoading(true);
    try {
      await register(form.name, form.email, form.password);
      navigate('/dashboard');
    } catch (err: unknown) {
      const d = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      if (Array.isArray(d)) setError(d.map((x: { msg: string }) => x.msg).join(', '));
      else setError(d ?? 'Registration failed.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex bg-slate-950">
      {/* Left panel — branding */}
      <div className="hidden lg:flex lg:w-1/2 relative flex-col justify-between p-10 overflow-hidden"
        style={{ background: 'linear-gradient(135deg, #1e1b4b 0%, #0f172a 60%, #0c0f1d 100%)' }}>
        <div className="absolute inset-0 pointer-events-none">
          <div className="absolute top-1/4 left-1/3 w-80 h-80 bg-indigo-600/20 rounded-full blur-3xl" />
          <div className="absolute bottom-1/4 right-1/4 w-60 h-60 bg-violet-600/15 rounded-full blur-3xl" />
        </div>
        <Link to="/" className="relative flex items-center gap-2.5 z-10">
          <div className="w-9 h-9 rounded-xl bg-indigo-600 flex items-center justify-center shadow-lg shadow-indigo-900/60">
            <ShieldCheck size={18} className="text-white" />
          </div>
          <span className="font-bold text-white text-xl tracking-tight">CredAI</span>
        </Link>
        <div className="relative z-10">
          <h2 className="text-4xl font-extrabold text-white leading-tight mb-4">
            Join the Next Era of<br />Credit Scoring
          </h2>
          <p className="text-slate-400 text-base leading-relaxed max-w-xs">
            Instant credit assessment without compromising sensitive financial raw data.
          </p>
        </div>
        <div className="relative z-10 text-xs text-slate-600">
          Not an official credit bureau score · For demonstration only
        </div>
      </div>

      {/* Right panel — form */}
      <div className="w-full lg:w-1/2 flex items-center justify-center p-8">
        <div className="w-full max-w-sm">
          {/* Mobile logo */}
          <Link to="/" className="lg:hidden flex items-center gap-2 mb-8 justify-center">
            <div className="w-8 h-8 rounded-lg bg-indigo-600 flex items-center justify-center">
              <ShieldCheck size={16} className="text-white" />
            </div>
            <span className="font-bold text-white text-lg">CredAI</span>
          </Link>

          <h1 className="text-2xl font-bold text-white mb-1">Create your account</h1>
          <p className="text-sm text-slate-400 mb-6">Start your privacy-first credit assessment</p>

          {/* Role selector */}
          <div className="grid grid-cols-3 gap-1 p-1 rounded-xl bg-slate-900 border border-white/[0.06] mb-6">
            {(['APPLICANT', 'INSTITUTION', 'ADMIN'] as RegisterRole[]).map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => setRoleTab(r)}
                className={`py-2 text-xs font-semibold rounded-lg transition-colors ${
                  roleTab === r
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {r === 'APPLICANT' ? 'Applicant' : r === 'INSTITUTION' ? 'Institution' : 'Admin'}
              </button>
            ))}
          </div>

          {roleTab === 'APPLICANT' ? (
            <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label className="label">Full name</label>
              <input type="text" required className="input-field" value={form.name}
                onChange={set('name')} placeholder="Jane Doe" />
            </div>
            <div>
              <label className="label">Email address</label>
              <input type="email" required className="input-field" value={form.email}
                onChange={set('email')} placeholder="you@example.com" />
            </div>
            <div>
              <label className="label">Password</label>
              <div className="relative">
                <input type={showPw ? 'text' : 'password'} required minLength={8} className="input-field pr-11"
                  value={form.password} onChange={set('password')} placeholder="At least 8 characters" />
                <button type="button" onClick={() => setShowPw(!showPw)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300 transition-colors">
                  {showPw ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </div>
            <div>
              <label className="label">Confirm password</label>
              <input type="password" required className="input-field" value={form.confirm}
                onChange={set('confirm')} placeholder="Repeat password" />
            </div>

            {error && <ErrorMessage message={error} />}

              <button type="submit" disabled={loading}
                className="btn-primary w-full flex items-center justify-center gap-2 py-3 mt-2">
                {loading ? <><Spinner size={16} /> Creating account…</> : 'Create account'}
              </button>
            </form>
          ) : (
            <div className="rounded-xl border border-amber-500/20 bg-amber-500/5 p-4 text-xs text-slate-300 space-y-2">
              <p className="font-semibold text-amber-300">
                {roleTab === 'INSTITUTION' ? 'Institution' : 'Admin'} accounts are provisioned by platform administrators.
              </p>
              <p className="text-slate-400">
                Public self-registration is restricted to Applicant accounts. Use the demo credentials below on the Sign in page.
              </p>
            </div>
          )}

          {/* Role-specific demo account */}
          <div className="mt-6 rounded-xl border border-white/[0.06] bg-slate-900/50 p-4 space-y-2">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-slate-300">
                {roleTab === 'APPLICANT' ? 'Applicant' : roleTab === 'INSTITUTION' ? 'Institution' : 'Admin'} Demo Account
              </span>
              <span className="text-[10px] text-slate-500">Password: DemoPass123!</span>
            </div>
            <div className="space-y-1.5">
              {ROLE_DEMOS[roleTab].map(({ label, email: demoEmail }) => (
                <Link
                  key={demoEmail}
                  to="/login"
                  className="w-full flex items-center justify-between text-xs px-3 py-2
                             rounded-lg bg-white/[0.03] hover:bg-white/[0.07] text-slate-300
                             hover:text-white transition-colors border border-white/[0.04]"
                >
                  <span>{label}</span>
                  <span className="font-mono text-indigo-300 text-[11px]">{demoEmail}</span>
                </Link>
              ))}
            </div>
          </div>

          <p className="text-center text-sm text-slate-500 mt-6">
            Already have an account?{' '}
            <Link to="/login" className="text-indigo-400 font-semibold hover:text-indigo-300">
              Sign in
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}
