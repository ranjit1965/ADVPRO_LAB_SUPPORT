import React, { useState, useEffect, useRef } from 'react';
import { ArrowLeftRight, ArrowUpDown, Boxes, CircleAlert, CircleCheck, ClipboardList, Database, FileText, LayoutDashboard, LogOut, Mail, MapPin, Settings as SettingsIcon, User, Users, Wrench } from 'lucide-react';
import { api } from './api';
import { Assignments } from './pages/Assignments';
import { DailyEntry } from './pages/DailyEntry';
import { Dashboard } from './pages/Dashboard';
import { EmployeeDetail } from './pages/EmployeeDetail';
import { Employees } from './pages/Employees';
import { Inventory } from './pages/Inventory';
import { LocationDetail } from './pages/LocationDetail';
import { Locations } from './pages/Locations';
import { Login } from './pages/Login';
import { Maintenance } from './pages/Maintenance';
import { Reports } from './pages/Reports';
import { Requests } from './pages/Requests';
import { Settings } from './pages/Settings';
import { Transactions } from './pages/Transactions';
import { DeviceModal } from './components/devices';
import { DeviceCtx } from './components/ui';

export const NAV = [['Workspace', [['dashboard', LayoutDashboard, 'Dashboard'], ['maintenance', Wrench, 'Maintenance'], ['assets', Boxes, 'Inventory'], ['transactions', ArrowUpDown, 'Stock Transactions'], ['assignments', ArrowLeftRight, 'Assignments & Shifts'], ['requests', Mail, 'Product Requests'], ['daily', ClipboardList, 'Daily Entry']]],
  ['Manage', [['people', Users, 'Employees'], ['labs', MapPin, 'Locations'], ['reports', FileText, 'Reports'], ['settings', SettingsIcon, 'Settings']]]];

export const CRUMB = { daily: 'Daily Activity Entry', dashboard: 'Dashboard', assets: 'Inventory', assignments: 'Assignments & Shifts', transactions: 'Stock Transactions', maintenance: 'Maintenance', people: 'Employees', labs: 'Locations', employee: 'Employee details', location: 'Location details', requests: 'Product Requests', reports: 'Reports', settings: 'Settings' };

export const PAGES = { daily: DailyEntry, dashboard: Dashboard, assets: Inventory, maintenance: Maintenance, transactions: Transactions, assignments: Assignments, requests: Requests, people: Employees, employee: EmployeeDetail, labs: Locations, location: LocationDetail, reports: Reports, settings: Settings };

export function App() {
  const [state, setState] = useState(null);
  const [error, setError] = useState('');
  const [page, setPage] = useState('dashboard');
  const [sel, setSel] = useState(null);
  const [modal, setModal] = useState(null);
  const [device, setDevice] = useState(null); // id of the device whose details popup is open
  const [toastMsg, setToastMsg] = useState({ text: '' });
  const timer = useRef();
  // the basket survives page changes and reloads (kept in this browser only)
  const [basket, setBasket] = useState(() => { try { return JSON.parse(localStorage.getItem('ad_basket') || '[]'); } catch (e) { return []; } });
  useEffect(() => { try { localStorage.setItem('ad_basket', JSON.stringify(basket)); } catch (e) { /* ignore */ } }, [basket]);
  useEffect(() => { if (state) setBasket(b => b.filter(id => state.db.assets.some(a => a.id === id && a.status !== 'Dead'))); }, [state]);

  const [needLogin, setNeedLogin] = useState(false);
  const load = () => api('GET', 'state').then(st => { setState(st); setNeedLogin(false); setError(''); })
    .catch(e => { if (e.status === 401) { setNeedLogin(true); setState(null); } else setError(e.message); });
  useEffect(() => { load(); }, []);
  const logout = async () => { try { await api('POST', 'logout'); } catch (e) { /* ignore */ } setState(null); setNeedLogin(true); setPage('dashboard'); setModal(null); setDevice(null); };

  const toast = (text, bad = false) => { setToastMsg({ text, bad }); clearTimeout(timer.current); timer.current = setTimeout(() => setToastMsg({ text: '' }), bad ? 6000 : 3000); };
  const ctx = {
    state, page, sel, toast,
    go: (p, s) => { setPage(p); setSel(s ?? null); window.scrollTo(0, 0); },
    open: el => setModal(el),
    apply: r => { if (r && r.state) setState(r.state); },
    showDevice: id => setDevice(id),
    close: () => setModal(null),
    // Send a change to the Python backend; on success refresh everything and close the dialog. Returns true / false.
    run: async (method, path, body) => {
      try { const r = await api(method, path, body); setState(r.state); setModal(null); toast(r.message); return true; }
      catch (e) { if (e.status === 401) { setState(null); setNeedLogin(true); setModal(null); } toast(e.message, true); return false; }
    },
    me: state ? state.me : null,
    isAdmin: !!(state && state.me && state.me.role === 'admin'),
    pendingRequests: state ? (state.db.requests || []).filter(r => r.status === 'Pending' && (state.me.role === 'admin' || r.requestedBy === state.me.name)).length : 0,
    basket, setBasket,
    addToBasket: ids => setBasket(b => [...b, ...ids.filter(id => !b.includes(id))]),
    // drop products on an employee / location / Inventory; moved products leave the basket
    move: async (ids, target) => {
      const ok = await ctx.run('POST', 'move', { assetIds: ids, target });
      if (ok) setBasket(b => b.filter(x => !ids.includes(x)));
    },
  };

  if (needLogin) return <Login onLogin={load} />;
  if (error) return <div style={{ padding: 40, fontFamily: 'sans-serif' }}><h2>Cannot reach the AssetDesk server</h2><p>{error}</p><p>Start it with <b>python server.py</b> and open <b>http://localhost:8000</b>.</p></div>;
  if (!state) return <div style={{ padding: 40, fontFamily: 'sans-serif', color: '#667085' }}>Loading…</div>;
  const staffBlocked = !ctx.isAdmin && ['people', 'employee', 'labs', 'location', 'reports', 'settings'].includes(page);
  const Page = staffBlocked ? Dashboard : PAGES[page];
  const active = page === 'employee' ? 'people' : page === 'location' ? 'labs' : page;
  // re-bind modal ctx to the latest state so open dialogs see fresh data
  const modalEl = modal && React.cloneElement(modal, { ctx });
  const go = NAV.filter(([label]) => ctx.isAdmin || label !== 'Manage');
  return <DeviceCtx.Provider value={ctx.showDevice}><div className="app">
    <header className="titlebar">
      <div className="brand"><div className="brand-mark"><Boxes /></div><strong>AssetDesk</strong><span className="crumb">{staffBlocked ? 'Dashboard' : CRUMB[page]}</span></div>
      <div className="top-right"><span className="today">{new Date().toLocaleDateString('en-IN', { weekday: 'short', day: '2-digit', month: 'short', year: 'numeric' })}</span>
        <span className="profile"><User />{ctx.me.name}<small>{ctx.isAdmin ? 'Admin' : 'Staff'}</small></span>
        <button className="title-btn" onClick={logout}><LogOut />Log out</button></div>
    </header>
    <div className="workarea">
      <nav className="sidebar" aria-label="Main menu">
        {go.map(([label, items]) => <React.Fragment key={label}><div className="nav-label">{label}</div>
          {items.map(([k, Ico, t]) => <button key={k} className={'nav-btn' + (active === k ? ' active' : '')} aria-current={active === k ? 'page' : undefined} title={t} data-page={k} onClick={() => ctx.go(k)}><Ico /><span>{t}</span>{k === 'requests' && ctx.pendingRequests > 0 && <b className="nav-badge">{ctx.pendingRequests}</b>}</button>)}</React.Fragment>)}
      </nav>
      <main className="content"><section className="page active" key={page + (sel || '')}><Page ctx={ctx} /></section></main>
    </div>
    <footer className="statusbar"><span><Database />{state.storage || 'Local files'}</span><span>{state.db.assets.length} products</span><span className="status-gap" /><span>User: {ctx.me.username}</span><span>AssetDesk 4.0</span></footer>
    {device && <DeviceModal ctx={ctx} id={device} onClose={() => setDevice(null)} />}
    {modalEl}
    <div className={'toast' + (toastMsg.text ? ' show' : '') + (toastMsg.bad ? ' bad' : '')} role="status">{toastMsg.bad ? <CircleAlert /> : <CircleCheck />}{toastMsg.text}</div>
  </div></DeviceCtx.Provider>;
}
