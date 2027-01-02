import React, { useState, useEffect, useRef } from 'react';
import { ArrowLeftRight, ArrowUpDown, Boxes, CalendarRange, CircleAlert, CircleCheck, ClipboardList, FileText, GraduationCap, LayoutDashboard, Mail, MapPin, MessageSquareWarning, Settings as SettingsIcon, Users, Wrench } from 'lucide-react';
import { api } from './api';
import { Assignments } from './pages/Assignments';
import { Complaints } from './pages/Complaints';
import { DailyEntry } from './pages/DailyEntry';
import { Dashboard } from './pages/Dashboard';
import { EmployeeDetail } from './pages/EmployeeDetail';
import { Employees } from './pages/Employees';
import { ExamStudents } from './pages/ExamStudents';
import { Inventory } from './pages/Inventory';
import { LocationDetail } from './pages/LocationDetail';
import { Locations } from './pages/Locations';
import { Login } from './pages/Login';
import { Maintenance } from './pages/Maintenance';
import { Monthly } from './pages/Monthly';
import { Reports } from './pages/Reports';
import { Requests } from './pages/Requests';
import { Settings } from './pages/Settings';
import { Transactions } from './pages/Transactions';
import { DeviceModal } from './components/devices';
import { PendingModal, pendingWork } from './components/pending';
import { Sidebar, Topbar } from './components/shell';
import { DeviceCtx } from './components/ui';

const MENU = [['dashboard', LayoutDashboard, 'Dashboard'], ['daily', ClipboardList, 'Daily Entry'], ['monthly', CalendarRange, 'Monthly Report'], ['assets', Boxes, 'Inventory'], ['complaints', MessageSquareWarning, 'Complaints'], ['exams', GraduationCap, 'Exam Students'], ['maintenance', Wrench, 'Maintenance'], ['transactions', ArrowUpDown, 'Stock Transactions'], ['assignments', ArrowLeftRight, 'Assignments & Shifts'], ['requests', Mail, 'Product Requests']];
const MANAGE = [['people', Users, 'Employees'], ['labs', MapPin, 'Locations'], ['reports', FileText, 'Reports']];

export const PAGES = { daily: DailyEntry, monthly: Monthly, complaints: Complaints, exams: ExamStudents, dashboard: Dashboard, assets: Inventory, maintenance: Maintenance, transactions: Transactions, assignments: Assignments, requests: Requests, people: Employees, employee: EmployeeDetail, labs: Locations, location: LocationDetail, reports: Reports, settings: Settings };

export function App() {
  const [state, setState] = useState(null);
  const [error, setError] = useState('');
  const [page, setPage] = useState('dashboard');
  const [sel, setSel] = useState(null);
  const [modal, setModal] = useState(null);
  const [drawer, setDrawer] = useState(false); // phones: the menu slides in from the left
  const [device, setDevice] = useState(null); // id of the device whose details popup is open
  const [toastMsg, setToastMsg] = useState({ text: '' });
  const timer = useRef();
  // the basket survives page changes and reloads (kept in this browser only)
  const [basket, setBasket] = useState(() => { try { return JSON.parse(localStorage.getItem('ad_basket') || '[]'); } catch (e) { return []; } });
  useEffect(() => { try { localStorage.setItem('ad_basket', JSON.stringify(basket)); } catch (e) { /* ignore */ } }, [basket]);
  useEffect(() => { if (state) setBasket(b => b.filter(id => state.db.assets.some(a => a.id === id && a.status !== 'Dead'))); }, [state]);

  const [needLogin, setNeedLogin] = useState(false), [expired, setExpired] = useState(false);
  // after a login (not on a page reload) the pending issues and complaints are shown once
  const load = fresh => api('GET', 'state').then(st => { setState(st); setNeedLogin(false); setError(''); if (fresh && pendingWork(st.db).total) setModal(<PendingModal />); })
    .catch(e => { if (e.status === 401) { setNeedLogin(true); setState(null); } else setError(e.message); });
  useEffect(() => { load(); }, []);
  const logout = async () => { try { await api('POST', 'logout'); } catch (e) { /* ignore */ } setState(null); setExpired(false); setNeedLogin(true); setPage('dashboard'); setDrawer(false); setModal(null); setDevice(null); };

  const toast = (text, bad = false) => { setToastMsg({ text, bad }); clearTimeout(timer.current); timer.current = setTimeout(() => setToastMsg({ text: '' }), bad ? 6000 : 3000); };
  const ctx = {
    state, page, sel, toast,
    go: (p, s) => { setDrawer(false); setPage(p); setSel(s ?? null); window.scrollTo(0, 0); },
    open: el => setModal(el),
    apply: r => { if (r && r.state) setState(r.state); },
    showDevice: id => setDevice(id),
    close: () => setModal(null),
    // Send a change to the Python backend; on success refresh everything and close the dialog. Returns true / false.
    run: async (method, path, body) => {
      try { const r = await api(method, path, body); setState(r.state); setModal(null); toast(r.message); return true; }
      catch (e) { if (e.status === 401) { setState(null); setExpired(true); setNeedLogin(true); setModal(null); } toast(e.message, true); return false; }
    },
    me: state ? state.me : null,
    isAdmin: !!(state && state.me && state.me.role === 'admin'),
    seesPeople: !!(state && state.me && state.me.role === 'admin' && !state.me.lab), // Employees page and everybody's month: not for lab support
    pendingRequests: state ? (state.db.requests || []).filter(r => r.status === 'Pending' && (state.me.role === 'admin' || r.requestedBy === state.me.name)).length : 0,
    basket, setBasket,
    addToBasket: ids => setBasket(b => [...b, ...ids.filter(id => !b.includes(id))]),
    // drop products on an employee / location / Inventory; moved products leave the basket
    move: async (ids, target) => {
      const ok = await ctx.run('POST', 'move', { assetIds: ids, target });
      if (ok) setBasket(b => b.filter(x => !ids.includes(x)));
    },
  };

  if (needLogin) return <Login expired={expired} onLogin={() => load(true)} />;
  if (error) return <div style={{ padding: 40, fontFamily: 'sans-serif' }}><h2>Cannot reach the AssetDesk server</h2><p>{error}</p><p>Start it with <b>python server.py</b> and open <b>http://localhost:8000</b>.</p></div>;
  if (!state) return <div style={{ padding: 40, fontFamily: 'sans-serif', color: '#667085' }}>Loading…</div>;
  const staffBlocked = (!ctx.isAdmin && ['labs', 'location', 'reports', 'settings'].includes(page)) || (!ctx.seesPeople && ['people', 'employee'].includes(page));
  const manage = MANAGE.filter(([k]) => k !== 'people' || ctx.seesPeople);
  const Page = staffBlocked ? Dashboard : PAGES[page];
  const active = page === 'employee' ? 'people' : page === 'location' ? 'labs' : page;
  // re-bind modal ctx to the latest state so open dialogs see fresh data
  const modalEl = modal && React.cloneElement(modal, { ctx });
  const pages = ctx.isAdmin ? [...MENU, ...manage, ['settings', SettingsIcon, 'Settings']] : MENU;
  return <DeviceCtx.Provider value={ctx.showDevice}><div className="app">
    <Sidebar ctx={ctx} menu={MENU} manage={manage} active={staffBlocked ? 'dashboard' : active} onLogout={logout} drawer={drawer} onClose={() => setDrawer(false)} />
    <div className="main">
      <Topbar ctx={ctx} pages={pages} onLogout={logout} drawer={drawer} onMenu={() => setDrawer(true)} />
      <main className="content"><section className="page active" key={page + (sel || '')}><Page ctx={ctx} /></section></main>
    </div>
    {device && <DeviceModal ctx={ctx} id={device} onClose={() => setDevice(null)} />}
    {modalEl}
    <div className={'toast' + (toastMsg.text ? ' show' : '') + (toastMsg.bad ? ' bad' : '')} role="status">{toastMsg.bad ? <CircleAlert /> : <CircleCheck />}{toastMsg.text}</div>
  </div></DeviceCtx.Provider>;
}
