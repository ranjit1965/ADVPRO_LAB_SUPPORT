import { useEffect, useRef, useState } from 'react';
import { Bell, Boxes, Building2, CalendarDays, ChevronDown, ChevronRight, Clock, LogOut, Menu, PanelLeftClose, PanelLeftOpen, Search, Settings, X } from 'lucide-react';

// The window around every screen: left menu and top bar (same look as the Daily Entry Report software).
const read = (k, d) => { try { return localStorage.getItem(k) ?? d; } catch (e) { return d; } };
const keep = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* ignore */ } };
export const initials = n => (n || '?').split(/[\s.]+/).filter(Boolean).map(x => x[0]).join('').slice(0, 2).toUpperCase();
export const dmy = d => String(d || '').split('-').reverse().join('/');

export function Sidebar({ ctx, menu, manage, active, onLogout, drawer, onClose }) {
  const [narrow, setNarrow] = useState(() => read('ad_menu_small', '') === '1');
  const setSmall = setNarrow, small = narrow && !drawer; // the phone menu always shows its labels
  const closeRef = useRef();
  useEffect(() => {
    if (!drawer) return undefined;
    const back = document.activeElement;
    closeRef.current.focus();
    const key = e => { if (e.key === 'Escape') onClose(); };
    // a window made wider than a phone gets the normal menu back
    const wide = window.matchMedia('(min-width:701px)'), grown = () => { if (wide.matches) onClose(); };
    window.addEventListener('keydown', key); wide.addEventListener('change', grown);
    document.body.classList.add('menu-open');
    return () => { window.removeEventListener('keydown', key); wide.removeEventListener('change', grown); document.body.classList.remove('menu-open'); if (back && back.focus) back.focus(); };
  }, [drawer]);
  const openComplaints = (ctx.state.db.complaints || []).filter(c => c.status !== 'Solved').length;
  const inManage = manage.some(([k]) => k === active);
  const [open, setOpen] = useState(() => read('ad_menu_manage', '1') === '1');
  const toggle = () => { setSmall(!small); keep('ad_menu_small', small ? '' : '1'); };
  const toggleManage = () => {
    if (small) { setSmall(false); keep('ad_menu_small', ''); setOpen(true); return; }
    setOpen(!open); keep('ad_menu_manage', open ? '' : '1');
  };
  const item = ([k, Ico, t], sub) => <button key={k} className={'nav-btn' + (sub ? ' sub' : '') + (active === k ? ' active' : '')} aria-current={active === k ? 'page' : undefined} title={t} data-page={k} onClick={() => ctx.go(k)}>
    <Ico /><span>{t}</span>{k === 'requests' && ctx.pendingRequests > 0 && <b className="nav-badge">{ctx.pendingRequests}</b>}{k === 'complaints' && openComplaints > 0 && <b className="nav-badge">{openComplaints}</b>}</button>;
  return <>{drawer && <div className="menu-shade" onClick={onClose} />}<aside className={'sidebar' + (small ? ' small' : '') + (drawer ? ' open' : '')}>
    <div className="brand"><div className="brand-mark"><Boxes /></div><div><strong>AssetDesk</strong><small>Advantage Pro · Advpro</small></div><button ref={closeRef} className="icon-btn menu-close" aria-label="Close the menu" onClick={onClose}><X /></button></div>
    <nav aria-label="Main menu">
      {menu.map(x => item(x))}
      {ctx.isAdmin && <><button className={'nav-btn' + (inManage && (!open || small) ? ' active' : '')} aria-expanded={open} title="Manage" data-group="manage" onClick={toggleManage}><Building2 /><span>Manage</span><ChevronRight className={'nav-arrow' + (open ? ' open' : '')} /></button>
        {open && !small && manage.map(x => item(x, true))}</>}
    </nav>
    <div className="sidebar-bottom">
      {ctx.isAdmin && item(['settings', Settings, 'Settings'])}
      <button className="nav-btn" title="Log out" onClick={onLogout}><LogOut /><span>Exit</span></button>
      <button className="nav-btn quiet collapse" title={small ? 'Expand the menu' : 'Collapse the menu'} onClick={toggle}>{small ? <PanelLeftOpen /> : <PanelLeftClose />}<span>Collapse</span></button>
    </div>
  </aside></>;
}

function GlobalSearch({ ctx, pages }) {
  const [q, setQ] = useState('');
  const [at, setAt] = useState(0);
  const [show, setShow] = useState(false);
  const { db } = ctx.state;
  const t = q.trim().toLowerCase();
  const has = (...xs) => xs.join(' ').toLowerCase().includes(t);
  const inStore = () => { keep('ad_inv_view', 'storage'); ctx.go('assets'); };
  const hits = !t ? [] : [
    ...pages.filter(([, , n]) => has(n)).slice(0, 3).map(([k, , n]) => ['Page', n, '', () => ctx.go(k)]),
    ...db.assets.filter(a => has(a.name, a.id, a.serial, a.brand, a.model)).slice(0, 6).map(a => ['Product', a.name, a.id + ' · ' + (a.employee || a.location), () => ctx.showDevice(a.id)]),
    ...(ctx.seesPeople ? db.people.filter(p => has(p.name, p.id, p.dept)).slice(0, 4).map(p => ['Employee', p.name, p.id + ' · ' + (p.dept || 'No department'), () => ctx.go('employee', p.id)]) : []),
    ...(ctx.isAdmin ? db.labs.filter(l => has(l)).slice(0, 4).map(l => ['Location', l, '', () => ctx.go('location', l)]) : []),
    ...(db.storeItems || []).filter(i => !i.productId && has(i.name, i.remarks, i.category)).slice(0, 4).map(i => ['Stored item', i.name, 'Quantity ' + (i.quantity || '—'), inStore]),
  ];
  const pick = h => { setQ(''); setShow(false); h[3](); };
  const key = e => {
    if (e.key === 'Escape') { setShow(false); return; }
    if (!hits.length) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); setAt((at + 1) % hits.length); }
    if (e.key === 'ArrowUp') { e.preventDefault(); setAt((at - 1 + hits.length) % hits.length); }
    if (e.key === 'Enter') { e.preventDefault(); pick(hits[Math.min(at, hits.length - 1)]); }
  };
  return <div className="gsearch"><Search /><input value={q} aria-label="Search" placeholder={ctx.seesPeople ? 'Search products, employees, locations...' : ctx.isAdmin ? 'Search products, locations...' : 'Search products, stored items...'}
    onChange={e => { setQ(e.target.value); setAt(0); setShow(true); }} onFocus={() => setShow(true)} onBlur={() => setShow(false)} onKeyDown={key} />
    {show && t && <div className="pop gsearch-list">{hits.length ? hits.map((h, i) => <button key={i} type="button" className={i === at ? 'on' : ''} onMouseDown={e => e.preventDefault()} onMouseEnter={() => setAt(i)} onClick={() => pick(h)}>
      <span><b>{h[1]}</b>{h[2] && <small>{h[2]}</small>}</span><em>{h[0]}</em></button>) : <div className="pop-empty">Nothing found for “{q.trim()}”</div>}</div>}
  </div>;
}

export function Topbar({ ctx, pages, onLogout, drawer, onMenu }) {
  const [now, setNow] = useState(() => new Date());
  const [menu, setMenu] = useState(false);
  const ref = useRef();
  useEffect(() => { const t = setInterval(() => setNow(new Date()), 15000); return () => clearInterval(t); }, []);
  useEffect(() => {
    if (!menu) return undefined;
    const away = e => { if (e.key === 'Escape' || (e.type === 'mousedown' && !ref.current.contains(e.target))) setMenu(false); };
    window.addEventListener('mousedown', away); window.addEventListener('keydown', away);
    return () => { window.removeEventListener('mousedown', away); window.removeEventListener('keydown', away); };
  }, [menu]);
  const role = ctx.isAdmin ? 'Admin' : 'Staff', n = ctx.pendingRequests;
  return <header className="topbar">
    <button className="icon-btn menu-btn" aria-label="Open the menu" aria-expanded={drawer} onClick={onMenu}><Menu /></button>
    <GlobalSearch ctx={ctx} pages={pages} />
    <div className="top-right">
      <span className="top-info"><CalendarDays />{now.toLocaleDateString('en-GB')}</span>
      <span className="top-info"><Clock />{now.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}</span>
      <span className="top-role">Role: <b>{role}</b></span>
      <button className="bell" title={n ? n + ' product request' + (n === 1 ? '' : 's') + ' pending' : 'No pending requests'} aria-label="Product requests" onClick={() => ctx.go('requests')}><Bell />{n > 0 && <i>{n > 9 ? '9+' : n}</i>}</button>
      <div className="profile" ref={ref}><button className="profile-btn" aria-expanded={menu} onClick={() => setMenu(!menu)}><span className="avatar">{initials(ctx.me.name)}</span><span className="who"><strong>{ctx.me.name}</strong><small>{role}</small></span><ChevronDown /></button>
        {menu && <div className="pop profile-menu"><div className="pop-empty">Signed in as {ctx.me.username}</div>
          {ctx.isAdmin && <button onClick={() => { setMenu(false); ctx.go('settings'); }}><Settings />Settings</button>}
          <button onClick={onLogout}><LogOut />Log out</button></div>}</div>
    </div>
  </header>;
}
