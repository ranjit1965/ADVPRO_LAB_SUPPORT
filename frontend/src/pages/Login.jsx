import { useEffect, useState } from 'react';
import { Eye, EyeOff, LogIn } from 'lucide-react';
import { api } from '../api';

// Same look as the sign-in page of the Daily Entry app. The pictures are in frontend/public.
export function Login({ onLogin, expired }) {
  const [u, setU] = useState(''), [p, setP] = useState(''), [show, setShow] = useState(false), [tried, setTried] = useState(false), [busy, setBusy] = useState(false);
  const [err, setErr] = useState(expired ? 'Session expired. Sign in again.' : '');
  const [old, setOld] = useState(false); // the old AssetDesk accounts are in use (no MongoDB, or LOGIN_SOURCE=assetdesk)
  useEffect(() => { api('GET', 'login').then(r => setOld(!r.daily)).catch(() => {}); }, []);
  const submit = async e => {
    e.preventDefault(); setTried(true); setErr('');
    if (!u.trim() || !p) return;
    setBusy(true);
    try { await api('POST', 'login', { username: u, password: p }); onLogin(); } catch (x) { setErr(x.message); }
    setBusy(false);
  };
  const noU = tried && !u.trim(), noP = tried && !p;
  return <div className="login-page">
    <header><picture><source media="(max-width: 700px)" srcSet="/advpro-logo.png" /><img src="/advpro-banner.png" alt="Advantage Pro, IT training division of Vectra Technosoft Pvt. Ltd." /></picture></header>
    <main><form className="login-form" onSubmit={submit} noValidate>
      {err && <div className="login-err" role="alert">{err}</div>}
      <label htmlFor="login-u">User ID</label>
      <div><input id="login-u" className={noU ? 'bad' : ''} value={u} onChange={e => setU(e.target.value)} autoFocus autoComplete="username" autoCapitalize="none" spellCheck={false} aria-invalid={noU} />{noU && <small className="f-err">User ID is required</small>}</div>
      <label htmlFor="login-p">Password</label>
      <div><span className="login-pw"><input id="login-p" className={noP ? 'bad' : ''} type={show ? 'text' : 'password'} value={p} onChange={e => setP(e.target.value)} autoComplete="current-password" aria-invalid={noP} />
        <button type="button" aria-label={show ? 'Hide the password' : 'Show the password'} onClick={() => setShow(!show)}>{show ? <EyeOff /> : <Eye />}</button></span>{noP && <small className="f-err">Password is required</small>}</div>
      <button className="btn primary login-go" disabled={busy}><LogIn />{busy ? 'Signing in…' : 'Sign in'}</button>
      {old && <small className="login-old">The old AssetDesk accounts are in use.</small>}
    </form></main>
    <footer>Last update on : {import.meta.env.VITE_UPDATED}</footer>
  </div>;
}
