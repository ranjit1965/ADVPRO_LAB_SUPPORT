import { useEffect, useState } from 'react';
import { Boxes } from 'lucide-react';
import { api } from '../api';

export function Login({ onLogin }) {
  const [u, setU] = useState(''), [p, setP] = useState(''), [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const [daily, setDaily] = useState(null);
  useEffect(() => { api('GET', 'login').then(r => setDaily(r.daily)).catch(() => {}); }, []);
  const [tried, setTried] = useState(false);
  const submit = async e => { e.preventDefault(); setTried(true); if (!u.trim() || !p) return; setBusy(true); setErr(''); try { await api('POST', 'login', { username: u, password: p }); onLogin(); } catch (x) { setErr(x.message); } setBusy(false); };
  return <div className="login-wrap"><form className="login-card" onSubmit={submit}>
    <div className="brand" style={{ padding: '0 0 18px' }}><div className="brand-mark"><Boxes /></div><div><strong style={{ color: 'var(--text)' }}>AssetDesk</strong><small>Office inventory</small></div></div>
    <h2>Sign in</h2><p>{daily === null ? 'Enter your username and password.' : daily ? 'Use your Daily Entry Report username and password.' : 'Use your AssetDesk account.'}</p>
    <div className={'form-group' + (tried && !u.trim() ? ' invalid' : '')}><label>Username<span className="req-star"> *</span></label><input value={u} onChange={e => setU(e.target.value)} autoFocus autoComplete="username" />{tried && !u.trim() && <small className="f-err">Username is required</small>}</div>
    <div className={'form-group' + (tried && !p ? ' invalid' : '')} style={{ marginTop: 12 }}><label>Password<span className="req-star"> *</span></label><input type="password" value={p} onChange={e => setP(e.target.value)} autoComplete="current-password" />{tried && !p && <small className="f-err">Password is required</small>}</div>
    {err && <div className="login-err">{err}</div>}
    <button className="btn primary" style={{ width: '100%', justifyContent: 'center', marginTop: 16, padding: 11 }} disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
  </form></div>;
}
