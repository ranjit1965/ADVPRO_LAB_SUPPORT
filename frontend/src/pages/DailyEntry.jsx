import { useEffect, useMemo, useRef, useState } from 'react';
import { Briefcase, Building2, ClipboardList, Clock, Eraser, GraduationCap, House, List, ListChecks, LogOut, Pencil, Plus, Printer, Save, Trash2, Upload, X } from 'lucide-react';
import { enc, readSheet } from '../api';
import { Modal, PageHead } from '../components/ui';
import { useCheck, whole } from '../validate';
import { underWarranty } from '../utils';

// Daily Activity Entry: each activity of the day with its time slot (lab administration)
const PLACE_ICONS = { Center: <Building2 />, College: <GraduationCap />, Corporate: <Briefcase />, 'Work from home': <House /> };
const TRAVEL = ['Home', 'Office', 'College', 'Center', 'Corporate', 'Tech Support'];
const NUMBERS = { students: 'Total students', totalCalls: 'Total calls', quantity: 'Activity quantity', gradeA: 'Grade A', gradeBplus: 'Grade B+', gradeBminus: 'Grade B-', gradeC: 'Grade C', gradeNR: 'Grade NR' };
const mins = t => { const m = /^(\d{1,2}):(\d{2})$/.exec(t || ''); return m ? +m[1] * 60 + +m[2] : null; };
export const hm = n => { if (!n || n < 0) return '0h'; const h = Math.floor(n / 60), m = n % 60; return (h ? h + 'h' : '') + (m ? (h ? ' ' : '') + m + 'm' : '') || '0h'; };
const fmtTime = v => { const d = v.replace(/[^0-9]/g, '').slice(0, 4); return d.length > 2 ? d.slice(0, 2) + ':' + d.slice(2) : d; };

export const Seg = ({ value, options, onChange, bad }) => <div className={'de-seg' + (bad ? ' bad' : '')}>{options.map(o => <button type="button" key={o} className={value === o ? 'on' : ''} onClick={() => onChange(value === o ? '' : o)}>{o}</button>)}</div>;
export const F = ({ label, req, children, wide, full, note, error }) => <div className={'de-f' + (wide ? ' wide' : '') + (full ? ' full' : '') + (error ? ' invalid' : '')}><label>{label}{req && <span className="de-req"> *</span>}{note && <small className="de-count">{note}</small>}</label>{children}{error && <small className="f-err" role="alert">{error}</small>}</div>;

// Where a product is. The names of the Locations page are matched by their number: "Computer Lab 1", "Lab-01" and "Lab 1" are all Lab 1.
const LABS = ['Lab 1', 'Lab 2', 'Lab 3', 'Lab 4', 'Lab 5'];
const labOf = loc => { const m = /lab\s*[-_#.]?\s*(?:no\.?\s*)?0*([1-5])(?!\d)/i.exec(loc || ''); return m ? 'Lab ' + m[1] : ''; };
const atCollege = loc => /college|\bclg\b/i.test(loc || '');
// "Outside lab" is everything the other choices of that field do not cover
const productsAt = (assets, place, hasCollege) => assets.filter(a => a.status !== 'Dead' && (
  place === 'Faculty laptop' ? a.employee && a.category === 'Laptop'
    : place === 'Faculty mouse' ? a.employee && a.category === 'Mouse'
      : place === 'College' ? !labOf(a.location) && atCollege(a.location)
        : place === 'Outside lab' ? !labOf(a.location) && !(hasCollege && atCollege(a.location))
          : labOf(a.location) === place));
const productLabel = a => a.name + ' (' + a.id + ')';

// Product dropdown grouped by type; a product that is not in the list can be typed
function ProductPick({ items, place, value, onChange, bad }) {
  const [typing, setTyping] = useState(false);
  if (!place) return <select disabled value=""><option value="">Choose the location first</option></select>;
  if (typing || !items.length) return <><input className={bad ? 'bad' : undefined} value={value} maxLength={120} placeholder="Type the product name" autoFocus={typing} onChange={e => onChange(e.target.value)} />
    {items.length ? <button type="button" className="de-link" onClick={() => { setTyping(false); onChange(''); }}>Choose from the list</button> : <small className="de-hint">No products saved for {place} yet, so type the name</small>}</>;
  const groups = {};
  items.forEach(a => (groups[a.category || 'Other'] = groups[a.category || 'Other'] || []).push(a));
  return <select className={bad ? 'bad' : undefined} value={value} onChange={e => { if (e.target.value === '__type') { setTyping(true); onChange(''); } else onChange(e.target.value); }}>
    <option value="">Select ({items.length})</option>
    {value && !items.some(a => productLabel(a) === value) && <option>{value}</option>}
    {Object.keys(groups).sort().map(g => <optgroup key={g} label={g}>{groups[g].map(a => <option key={a.id}>{productLabel(a)}</option>)}</optgroup>)}
    <option value="__type">Not in the list: type the name…</option></select>;
}

// Several products of one place: each one chosen is added to the list, one that is not saved can be typed
function ProductsPick({ items, place, value, onChange, bad }) {
  const [text, setText] = useState('');
  if (!place) return <select disabled value=""><option value="">Choose the place first</option></select>;
  const chosen = value ? value.split('; ') : [];
  const add = v => { if (v && !chosen.includes(v)) onChange([...chosen, v].join('; ')); };
  const typed = () => { add(text.replace(/;/g, ',').trim()); setText(''); };
  const groups = {};
  items.filter(a => !chosen.includes(productLabel(a))).forEach(a => (groups[a.category || 'Other'] = groups[a.category || 'Other'] || []).push(a));
  return <>
    {chosen.length > 0 && <div className="de-chips">{chosen.map(c => { const a = items.find(x => productLabel(x) === c); return <span key={c}><b>{c}</b>{a && <small>{underWarranty(a) ? 'Under warranty' : 'No warranty'}{a.status === 'Repair' ? ' · In repair' : ''}</small>}
      <button type="button" aria-label={'Remove ' + c} onClick={() => onChange(chosen.filter(x => x !== c).join('; '))}><X /></button></span>; })}</div>}
    <select className={bad ? 'bad' : undefined} value="" onChange={e => add(e.target.value)}><option value="">{items.length ? 'Add a product (' + items.length + ' here)' : 'No products saved for ' + place + ' yet'}</option>
      {Object.keys(groups).sort().map(g => <optgroup key={g} label={g}>{groups[g].map(a => <option key={a.id}>{productLabel(a)}</option>)}</optgroup>)}</select>
    <div className="de-grow"><input value={text} maxLength={120} placeholder="Not in the list? Type the product name" onChange={e => setText(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); typed(); } }} />
      <button type="button" className="btn" disabled={!text.trim()} onClick={typed}><Plus />Add</button></div></>;
}

// Dropdown that grows: + or Ctrl+A (while the dropdown has the focus) saves a new value in the database for everyone
export function GrowSelect({ ctx, list, value, onChange, bad, what }) {
  const [adding, setAdding] = useState(false);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const sel = useRef();
  const vals = (ctx.state.db.dropdowns || {})[list] || [];
  const stop = () => { setAdding(false); setText(''); setTimeout(() => sel.current && sel.current.focus(), 0); };
  const add = async () => {
    const v = text.trim();
    if (!v || busy) return;
    const have = vals.find(x => x.toLowerCase() === v.toLowerCase());
    setBusy(true);
    const ok = have || await ctx.run('POST', 'dropdowns/' + list + '/add', { value: v });
    setBusy(false);
    if (ok) { onChange(have || v); stop(); }
  };
  if (adding) return <div className="de-grow"><input autoFocus value={text} maxLength={80} placeholder={'New ' + what} aria-label={'New ' + what} onChange={e => setText(e.target.value)}
    onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); add(); } if (e.key === 'Escape') stop(); }} />
    <button type="button" className="btn primary" disabled={!text.trim() || busy} onClick={add}>Add</button><button type="button" className="btn" onClick={stop}>Cancel</button></div>;
  return <><div className="de-grow"><select ref={sel} className={bad ? 'bad' : undefined} value={value} onChange={e => onChange(e.target.value)}
    onKeyDown={e => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'a') { e.preventDefault(); setAdding(true); } }}>
    <option value="">Select</option>{vals.map(v => <option key={v}>{v}</option>)}{value && !vals.includes(value) && <option>{value}</option>}</select>
    <button type="button" className="btn" title={'Add a new ' + what + ' (Ctrl+A)'} aria-label={'Add a new ' + what} onClick={() => setAdding(true)}><Plus /></button></div>
    <small className="de-hint">{vals.length ? 'New value: + or Ctrl+A' : 'Nothing saved yet: add the first one with + or Ctrl+A'}</small></>;
}

function DETAILS(e) {
  const f = e.fields || {};
  const pick = k => f[k] || '';
  const map = {
    Class: [pick('faculty'), pick('college'), pick('dept') + (f.section ? ' ' + f.section : ''), pick('course'), pick('topic'), f.students ? f.students + ' students' : ''],
    Complaints: [pick('complaintId'), f.complaintBy ? 'by ' + f.complaintBy : '', pick('complaintType'), pick('sortStatus'), f.sortDate ? 'sort out ' + f.sortDate : '', pick('remarks')],
    'Lab Maintenance': [pick('maintPlace'), pick('maintWork'), pick('maintProducts'), pick('remarks')],
    'VPN Assign': [pick('vpnPlace'), pick('college'), pick('courseName'), f.students ? f.students + ' students' : ''],
    'Seminar / Work Shop': [pick('faculty'), pick('semType'), pick('role'), pick('college'), pick('dept'), f.students ? f.students + ' students' : ''],
    'Marketing Support': [pick('mktType'), pick('college'), f.totalCalls ? f.totalCalls + ' calls' : '', pick('fresh')],
    'Course Preparation': [pick('course'), pick('session'), pick('materialType'), pick('details')],
    'Self Learning / Knowledge Sharing': [pick('slType'), pick('course'), pick('session'), pick('details')],
    'Faculty Development': [pick('fdType'), pick('remarks')],
    'Travelling Time': [(f.fromPlace || '') + ' → ' + (f.toPlace || ''), pick('mode'), pick('purpose')],
    Others: [pick('heading'), pick('remarks')],
    'Create Complaint': [pick('raisedBy'), pick('complaintType'), pick('complaintLocation'), pick('complaint')],
    'Raise Complaint': [f.faculty ? 'by ' + f.faculty : '', pick('raiseLocation'), pick('issueName'), pick('prodLocation'), pick('product') || pick('prodType'), f.solution ? 'Solution: ' + f.solution : '', pick('issueRemarks')],
    Troubleshooting: [pick('compFrom'), pick('compName'), pick('workDone')],
    'Tech Support': [pick('techPlace'), pick('productBought'), f.buyQty ? 'Qty ' + f.buyQty : '', pick('techAddress')],
    Repair: [pick('prodLocation'), pick('product'), pick('repairedBy'), pick('remarks')],
    'Exam Admit': [pick('examType'), pick('examFile'), f.examCount ? f.examCount + ' students' : ''],
  };
  // an activity that no longer has a tab: show whatever was saved
  return (map[e.activity] || Object.values(f).map(String)).filter(Boolean).join(' · ') + (e.issue === 'Yes' ? ' · Issue: ' + e.issueText + (e.issueSolvedBy ? ' (solved by ' + e.issueSolvedBy + ')' : '') : '');
}

export function DailyEntry({ ctx }) {
  const st = ctx.state, db = st.db, dd = db.dropdowns || {};
  const acts = st.activities || [], places = st.places || ['Center'], dayStart = st.dayStart || '09:00';
  const me = ctx.me || {};
  const [user, setUser] = useState(me.username);
  const [date, setDate] = useState(st.today);
  const [act, setAct] = useState(acts[0] || '');
  const [editId, setEditId] = useState(null);
  const [sel, setSel] = useState(null);
  const blank = () => ({ timeFrom: '', timeTo: '', place: 'Center', fields: {}, issue: 'No', issueText: '' });
  const [f, setF] = useState(blank);
  const [sheet, setSheet] = useState(null); // students file chosen in Exam Admit: sent together with the entry
  const tabsRef = useRef();
  // on a phone the activity tabs are one row that slides: keep the chosen one in sight
  useEffect(() => { const box = tabsRef.current, on = box && box.querySelector('.on'); if (on && box.scrollWidth > box.clientWidth) box.scrollLeft = on.offsetLeft - box.offsetLeft - (box.clientWidth - on.offsetWidth) / 2; }, [act]);
  const drafts = useRef({}); // what was typed in the other tabs, so one tab's fields are never saved with another's
  const dayEntries = useMemo(() => (db.dailyEntries || []).filter(e => e.user === user && e.date === date).sort((a, b) => a.timeFrom.localeCompare(b.timeFrom)), [db, user, date]);
  const declared = (db.dayStatus || []).find(x => x.user === user && x.date === date);
  const nextFrom = dayEntries.reduce((t, e) => (mins(e.timeTo) > mins(t) ? e.timeTo : t), dayStart);
  const from = f.timeFrom || (editId ? '' : nextFrom);
  const dur = mins(f.timeTo) !== null && mins(from) !== null ? mins(f.timeTo) - mins(from) : 0;
  const total = dayEntries.reduce((n, e) => n + (e.minutes || 0), 0);
  const fld = k => f.fields[k] || '';
  const setFld = (k, v) => setF(o => ({ ...o, fields: { ...o.fields, [k]: v } }));
  // the required fields of each tab come from the server, so the form and the server always ask for the same ones
  const errs = {};
  Object.entries((st.activityRequired || {})[act] || {}).forEach(([k, label]) => { if (!String(fld(k)).trim()) errs[k] = label + ' is required'; });
  Object.entries(NUMBERS).forEach(([k, label]) => { errs[k] = errs[k] || whole(fld(k), label, 0, 99999); });
  if (act === 'Marketing Support' && !errs.totalCalls) {
    const graded = Object.keys(NUMBERS).filter(k => k.startsWith('grade')).reduce((n, k) => n + (Number(fld(k)) || 0), 0);
    if (graded > Number(fld('totalCalls'))) errs.totalCalls = 'The call grades add up to ' + graded + ', more than the total calls';
  }
  if (act === 'Travelling Time' && fld('toPlace') && fld('toPlace') === fld('fromPlace')) errs.toPlace = 'To place must be different from From place';
  if (act === 'VPN Assign') {
    errs.students = errs.students || whole(fld('students'), 'No. of students', 1, 99999);
    if (fld('vpnPlace') === 'College' && !fld('college')) errs.college = 'College name is required';
  }
  const comp = act === 'Complaints' ? (db.complaints || []).find(c => c.id === fld('complaintId')) : null;
  if (comp && fld('sortDate')) errs.sortDate = fld('sortDate') < comp.date ? 'Cannot be before the complaint date' : fld('sortStatus') === 'Solved' && fld('sortDate') > st.today ? 'A solved complaint cannot have a future date' : '';
  if (act === 'Tech Support' && !errs.buyQty) errs.buyQty = whole(fld('buyQty'), 'Quantity', 1, 99999);
  const good = t => mins(t) !== null && mins(t) < 1440 && +t.split(':')[1] < 60;
  const clash = good(from) && good(f.timeTo) && dayEntries.find(e => e.id !== editId && mins(from) < mins(e.timeTo) && mins(e.timeFrom) < mins(f.timeTo));
  errs.timeFrom = !from ? 'Time from is required' : !good(from) ? 'Enter the time as HH:MM, 00:00 to 23:59' : clash ? 'Overlaps ' + clash.activity + ' ' + clash.timeFrom + '-' + clash.timeTo : '';
  errs.timeTo = !f.timeTo ? 'Time to is required' : !good(f.timeTo) ? 'Enter the time as HH:MM, 00:00 to 23:59' : good(from) && dur <= 0 ? 'Must be after Time from' : '';
  errs.issueText = f.issue === 'Yes' && !f.issueText.trim() ? 'Describe the issue you faced' : '';
  const check = useCheck(errs);
  const er = k => check.err(k) && <small className="f-err" role="alert">{check.err(k)}</small>;
  const cls = k => (check.err(k) ? 'bad' : undefined);
  const inp = (k, ph, type) => <><input className={cls(k)} value={fld(k)} placeholder={ph} type={type || 'text'} inputMode={type === 'number' ? 'numeric' : undefined} min={type === 'number' ? 0 : undefined} maxLength={120} onChange={e => setFld(k, e.target.value)} />{er(k)}</>;
  const sel_ = (k, list, ph) => <><select className={cls(k)} value={fld(k)} onChange={e => setFld(k, e.target.value)}><option value="">{ph || 'Select'}</option>{(dd[list] || []).map(v => <option key={v}>{v}</option>)}{fld(k) && !(dd[list] || []).includes(fld(k)) && <option>{fld(k)}</option>}</select>{er(k)}</>;
  const area = (k, ph, max) => <><textarea className={cls(k)} maxLength={max || 500} value={fld(k)} placeholder={ph} onChange={e => setFld(k, e.target.value)} />{er(k)}</>;
  const cnt = (k, max) => fld(k).length + '/' + (max || 500);
  const pickOne = (k, list, onPick) => <><select className={cls(k)} value={fld(k)} onChange={e => (onPick ? onPick(e.target.value) : setFld(k, e.target.value))}><option value="">Select</option>{list.map(v => <option key={v} value={v}>{v}</option>)}{fld(k) && !list.includes(fld(k)) && <option>{fld(k)}</option>}</select>{er(k)}</>;
  const seg = (k, options) => <><Seg bad={!!check.err(k)} value={fld(k)} options={options} onChange={v => setFld(k, v)} />{er(k)}</>;
  const grow = (k, list, what) => <><GrowSelect key={k} ctx={ctx} list={list} what={what} bad={!!check.err(k)} value={fld(k)} onChange={v => setFld(k, v)} />{er(k)}</>;
  // choosing another place empties the product chosen for the old one
  const place_ = (k, options, clears) => pickOne(k, options, v => setF(o => ({ ...o, fields: { ...o.fields, [k]: v, ...Object.fromEntries(clears.map(c => [c, ''])) } })));
  const product = (k, placeKey, hasCollege, type) => { const items = productsAt(db.assets || [], fld(placeKey), hasCollege).filter(a => !type || a.category === type);
    return <><ProductPick key={act + fld(placeKey) + editId} items={items} place={fld(placeKey)} value={fld(k)} bad={!!check.err(k)} onChange={v => setFld(k, v)} />{er(k)}</>; };
  const typesAt = place => [...new Set(place ? productsAt(db.assets || [], place, false).map(a => a.category).filter(Boolean) : db.categories || [])].sort();
  // solved ones leave the list, except the one of the entry being edited
  const openComplaints = (db.complaints || []).filter(c => c.status !== 'Solved' || c.id === fld('complaintId')).slice().reverse();
  const complaintRows = act === 'Complaints' ? (db.dailyEntries || []).filter(e => e.activity === 'Complaints').sort((a, b) => (b.date + b.timeFrom).localeCompare(a.date + a.timeFrom)) : [];

  const clear = () => { check.reset(); setSheet(null); drafts.current = {}; setF(blank()); setEditId(null); setSel(null); };
  useEffect(clear, [user, date]);
  const startEdit = e => { check.reset(); setSheet(null); drafts.current = {}; setAct(e.activity); setEditId(e.id); setSel(e.id); setF({ timeFrom: e.timeFrom, timeTo: e.timeTo, place: e.place, fields: { ...e.fields }, issue: e.issue || 'No', issueText: e.issueText || '' }); window.scrollTo(0, 0); };
  const save = async () => {
    if (declared) return ctx.toast(date + ' is declared as ' + declared.declare + '. Set Declare to None first.', true);
    if (!check.ok()) return;
    if (act === 'Others' && dur > 60 && !confirm('This Others entry is ' + hm(dur) + ' long (more than 1 hour). Others time is not counted as activity performance. Save anyway?')) return;
    const body = { user, date, activity: act, timeFrom: from, timeTo: f.timeTo, place: f.place, fields: f.fields, issue: f.issue, issueText: f.issue === 'Yes' ? f.issueText : '' };
    if (act === 'Exam Admit' && sheet) body.examFile = sheet;
    const ok = await ctx.run(editId ? 'PUT' : 'POST', editId ? 'daily/' + enc(editId) : 'daily', body);
    if (ok) clear();
  };
  const del = async () => { if (editId && confirm('Delete this entry?')) { if (await ctx.run('DELETE', 'daily/' + enc(editId))) clear(); } };
  const declare = v => ctx.run('POST', 'daily/declare', { user, date, declare: v });
  useEffect(() => {
    const k = e => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); } };
    window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k);
  });

  // the people of the Daily Entry Report app; somebody who has left stays visible in an older entry
  const faculty = pickOne('faculty', (db.people || []).filter(x => !x.old).map(x => x.name).sort((a, b) => a.localeCompare(b)));
  const forms = {
    Class: <div className="de-grid">
      <F label="Faculty name" wide>{faculty}</F>
      <F label="College name" req wide>{sel_('college', 'colleges')}</F><F label="Dept" req>{sel_('dept', 'depts')}</F><F label="Sec">{sel_('section', 'sections')}</F><F label="YOP">{sel_('yop', 'yop')}</F>
      <F label="Course" req wide>{sel_('course', 'courses')}</F><F label="Chapter / Session No.">{inp('session', 'e.g. 4')}</F><F label="Total students">{inp('students', 'Numbers only', 'number')}</F>
      <F label="Topic covered" req full note={cnt('topic')}>{area('topic', 'What did you teach / handle in the lab?')}</F></div>,
    'Seminar / Work Shop': <div className="de-grid">
      <F label="Faculty name" wide>{faculty}</F>
      <F label="Type" req wide><Seg bad={!!check.err('semType')} value={fld('semType')} options={['Guest Lecture', 'IV / Work Shop', 'Internship']} onChange={v => setFld('semType', v)} />{er('semType')}</F>
      <F label="Role" wide><Seg bad={!!check.err('role')} value={fld('role')} options={['Main Faculty', 'Assistance Faculty']} onChange={v => setFld('role', v)} />{er('role')}</F>
      <F label="College name" req wide>{sel_('college', 'colleges')}</F><F label="Dept" req>{sel_('dept', 'depts')}</F><F label="Sec">{sel_('section', 'sections')}</F><F label="Total students">{inp('students', '', 'number')}</F>
      <F label="YOP">{sel_('yop', 'yop')}</F><F label="Database collected" wide><Seg bad={!!check.err('database')} value={fld('database')} options={['Yes', 'No']} onChange={v => setFld('database', v)} />{er('database')}</F>
      <F label="Remarks" full note={cnt('remarks')}>{area('remarks', '')}</F></div>,
    'Marketing Support': <div className="de-grid">
      <F label="Marketing type" req full><Seg bad={!!check.err('mktType')} value={fld('mktType')} options={['Counseling', 'Database Creation/Download', 'Lab Creation - Check', 'Mailers', 'Registration', 'SMS', 'TC calls']} onChange={v => setFld('mktType', v)} />{er('mktType')}</F>
      <F label="College name / Database name" req wide>{sel_('college', 'colleges')}</F><F label="Dept / File name">{sel_('dept', 'depts')}</F><F label="Sec">{sel_('section', 'sections')}</F><F label="YOP">{sel_('yop', 'yop')}</F>
      <F label="Total calls" req>{inp('totalCalls', '', 'number')}</F><F label="Fresh / Repeat" wide><Seg bad={!!check.err('fresh')} value={fld('fresh')} options={['Fresh', 'Repeat']} onChange={v => setFld('fresh', v)} />{er('fresh')}</F>
      <fieldset className="de-box full"><legend>Call grades</legend><div className="de-grades">{[['gradeA', 'A'], ['gradeBplus', 'B+'], ['gradeBminus', 'B-'], ['gradeC', 'C'], ['gradeNR', 'NR']].map(([k, l]) => <F key={k} label={l}>{inp(k, '', 'number')}</F>)}</div></fieldset>
      <F label="Remarks" full note={cnt('remarks')}>{area('remarks', '')}</F></div>,
    'Course Preparation': <div className="de-grid">
      <F label="Course ID" req wide>{sel_('course', 'courses')}</F><F label="Chapter / Session No.">{inp('session', 'e.g. 3')}</F><F label="Material type">{sel_('materialType', 'materialTypes')}</F><F label="Activity quantity">{inp('quantity', 'Numbers only', 'number')}</F>
      <F label="Stored location" wide>{inp('stored', '\\\\server\\share\\folder')}<small className="de-hint">Add the folder after the server path, or type the full path</small></F>
      <F label="Session details (what you have done)" req wide note={cnt('details')}>{area('details', 'Type the chapter / session details')}</F></div>,
    'Self Learning / Knowledge Sharing': <div className="de-grid">
      <F label="Type" req full><Seg bad={!!check.err('slType')} value={fld('slType')} options={['Self Learning', 'Knowledge Sharing', 'Class Attended', 'Lab Support']} onChange={v => setFld('slType', v)} />{er('slType')}</F>
      <F label="Course ID" req wide>{sel_('course', 'courses')}</F><F label="Chapter / Session No.">{inp('session', '')}</F><F label="Chap / Session type">{sel_('sessionType', 'sessionTypes')}</F><F label="Material type">{sel_('materialType', 'materialTypes')}</F>
      <F label="Session details (what you have done)" req full note={cnt('details')}>{area('details', 'What you learned, shared or attended')}</F></div>,
    'Faculty Development': <div className="de-grid">
      <F label="Type" req wide>{sel_('fdType', 'fdTypes')}</F><F label="Remarks" req wide note={cnt('remarks')}>{area('remarks', 'What was discussed, or the break details')}</F></div>,
    'Travelling Time': <div className="de-grid">
      <F label="From place" req full><Seg bad={!!check.err('fromPlace')} value={fld('fromPlace')} options={TRAVEL} onChange={v => setFld('fromPlace', v)} />{er('fromPlace')}</F>
      <F label="To place" req full><Seg bad={!!check.err('toPlace')} value={fld('toPlace')} options={TRAVEL} onChange={v => setFld('toPlace', v)} />{er('toPlace')}</F>
      <F label="Mode of travel" req wide>{sel_('mode', 'travelModes')}</F><F label="Purpose" req wide>{grow('purpose', 'travelPurposes', 'purpose')}</F>
      <F label="Remarks" full note={cnt('remarks')}>{area('remarks', '')}</F></div>,
    Others: <div className="de-grid">
      <F label="Heading" req wide>{sel_('heading', 'othersHeadings', 'Select a heading')}</F><F label="Remarks" wide note={cnt('remarks')}>{area('remarks', 'Describe the activity (optional)')}</F>
      <div className="de-info full"><b>Please note:</b> time entered under Others is not part of activity performance. An Others entry longer than <b>1 hour</b> asks you to confirm before it is saved. Meetings should be entered in <b>Faculty Development</b>.</div></div>,
    Complaints: <div className="de-grid">
      <F label="Created complaint" req full><select className={cls('complaintId')} value={fld('complaintId')} onChange={e => setFld('complaintId', e.target.value)}><option value="">Select ({openComplaints.length} open)</option>
        {openComplaints.map(c => <option key={c.id} value={c.id}>{[c.id, c.employee, c.type, c.date].join(' · ')}</option>)}</select>{er('complaintId')}
        {!openComplaints.length && <small className="de-hint">No open complaints. Create one on the Complaints page and it appears here.</small>}</F>
      {comp && <div className="de-facts full"><span><small>Who gave complaint</small><b>{comp.employee}</b></span><span><small>Type of complaint</small><b>{comp.type}</b></span><span><small>Given on</small><b>{comp.date}</b></span><span><small>Location</small><b>{comp.location}</b></span><p>{comp.details}</p></div>}
      <F label="Status" req wide>{seg('sortStatus', ['Pending', 'In progress', 'Solved'])}</F>
      <F label="Sort out date" req wide><input type="date" className={cls('sortDate')} value={fld('sortDate')} min={comp ? comp.date : undefined} max={fld('sortStatus') === 'Solved' ? st.today : undefined} onChange={e => setFld('sortDate', e.target.value)} />{er('sortDate')}
        <small className="de-hint">{fld('sortStatus') === 'Solved' ? 'The day it was solved' : 'The day it will be solved'}</small></F>
      <F label="Remarks" full note={cnt('remarks')}>{area('remarks', 'What was done (optional)')}</F></div>,
    'Raise Complaint': <div className="de-grid">
      <F label="Raised by (faculty name)" wide>{faculty}</F>
      <F label="Raise complaint location" req wide>{grow('raiseLocation', 'complaintLocations', 'location')}</F>
      <F label="Issue name" req wide>{sel_('issueName', 'issueNames', 'Select the issue')}</F>
      <F label="Product location" wide>{place_('prodLocation', [...LABS, 'Faculty laptop', 'Faculty mouse'], ['prodType', 'product'])}</F>
      <F label="Type of product">{pickOne('prodType', typesAt(fld('prodLocation')), v => setF(o => ({ ...o, fields: { ...o.fields, prodType: v, product: '' } })))}</F>
      <F label="Product name">{product('product', 'prodLocation', false, fld('prodType'))}</F>
      <F label="Solution" wide note={cnt('solution')}>{area('solution', 'How it was solved, or can be solved')}</F>
      <F label="Remarks" wide note={cnt('issueRemarks')}>{area('issueRemarks', 'Optional')}</F>
      <div className="de-info full">The time of a Raise Complaint entry is counted with <b>Others</b>, not as activity performance. {ctx.isAdmin ? 'You add the issue names in Settings › Dropdown values.' : 'The admin adds the issue names in Settings › Dropdown values.'}</div></div>,
    Troubleshooting: <div className="de-grid">
      <F label="Component from" req wide>{place_('compFrom', [...LABS, 'College', 'Outside lab'], ['compName'])}</F>
      <F label="Component name" req wide>{product('compName', 'compFrom', true)}</F>
      <F label="Troubleshoot work" req full note={cnt('workDone', 1000)}>{area('workDone', 'What was the problem and what did you do?', 1000)}</F></div>,
    'Tech Support': <div className="de-grid">
      <F label="Tech support place" req wide>{grow('techPlace', 'techPlaces', 'place')}</F>
      <F label="Product bought" req>{inp('productBought', 'Product name')}</F><F label="Quantity" req>{inp('buyQty', '', 'number')}</F>
      <F label="Tech support address" full note={cnt('techAddress')}>{area('techAddress', 'Shop or service center address')}</F></div>,
    Repair: <div className="de-grid">
      <F label="Product location" req wide>{place_('prodLocation', [...LABS, 'Outside lab'], ['product'])}</F>
      <F label="Product name" req wide>{product('product', 'prodLocation', false)}</F>
      <F label="How repaired" req wide>{seg('repairedBy', ['Self', 'Given to shop'])}</F>
      <F label="Remarks" wide note={cnt('remarks')}>{area('remarks', 'Optional')}</F></div>,
    'Lab Maintenance': <div className="de-grid">
      <F label="Maintenance place" req wide>{place_('maintPlace', [...LABS, 'Outside lab'], ['maintProducts'])}</F>
      <F label="Work done" req wide>{seg('maintWork', ['Replace', 'Cleaning'])}</F>
      <F label="Products" req full><ProductsPick key={fld('maintPlace') + editId} items={productsAt(db.assets || [], fld('maintPlace'), false)} place={fld('maintPlace')} value={fld('maintProducts')} bad={!!check.err('maintProducts')} onChange={v => setFld('maintProducts', v)} />{er('maintProducts')}</F>
      <F label="Remarks" full note={cnt('remarks')}>{area('remarks', 'Optional')}</F></div>,
    'Exam Admit': <div className="de-grid">
      <F label="Exam type" req wide>{grow('examType', 'examTypes', 'exam type')}</F>
      <F label="Students list (Excel)" wide><div className="de-grow"><label className="btn upload-btn"><Upload />{sheet || fld('examFile') ? 'Change file' : 'Import file'}<input type="file" accept=".xlsx,.xlsm,.csv,.xls" className="sr-only" onChange={e => readSheet(e, st.maxUpload).then(x => x && setSheet(x)).catch(x => ctx.toast(x.message, true))} /></label>
        <span className="de-file">{sheet ? sheet.name : fld('examFile') ? fld('examFile') + ' (' + fld('examCount') + ' students)' : 'No file chosen'}</span>{sheet && <button type="button" className="btn" aria-label="Remove the file" onClick={() => setSheet(null)}><X /></button>}</div>
        <small className="de-hint">Optional: the students admitted for this exam. It is kept in Exam Students.</small></F></div>,
    'VPN Assign': <div className="de-grid">
      <F label="Assigned at" req wide>{seg('vpnPlace', ['Center', 'College'])}</F>
      {fld('vpnPlace') === 'College' && <F label="College name" req wide>{sel_('college', 'colleges')}</F>}
      <F label="No. of students" req>{inp('students', 'Numbers only', 'number')}</F>
      <F label="Course name" req wide><input className={cls('courseName')} list="vpn-courses" value={fld('courseName')} maxLength={120} placeholder="Type or choose" onChange={e => setFld('courseName', e.target.value)} /><datalist id="vpn-courses">{(dd.courses || []).map(c => <option key={c}>{c}</option>)}</datalist>{er('courseName')}</F></div>,
  };
  const users = ctx.isAdmin && st.users && st.users.length ? st.users : [{ username: me.username, name: me.name }];
  const uname = (users.find(u => u.username === user) || me).name;

  return <div className="daily">
    <PageHead title="Daily Activity Entry" text="Record each activity with its time slot. Saved entries for the day appear in the grid below.">
      <button className="btn" onClick={() => ctx.open(<MyEntries ctx={ctx} user={user} name={uname} onPick={d => { setDate(d); ctx.close(); }} />)}><List />My entries</button>
      <button className="btn" onClick={() => window.print()}><Printer />Print</button>
    </PageHead>
    <div className="panel de-head"><div className="de-grid">
      <F label="Name" req wide>{ctx.isAdmin ? <select value={user} onChange={e => setUser(e.target.value)}>{users.map(u => <option key={u.username} value={u.username}>{u.name} ({u.username})</option>)}</select>
        : <input value={me.name + ' (' + me.username + ')'} readOnly />}</F>
      <F label="Activity date" req><input type="date" value={date} max={st.today} onChange={e => e.target.value && setDate(e.target.value)} /></F>
      <F label="Declare"><select value={declared ? declared.declare : ''} onChange={e => declare(e.target.value)}><option value="">None (optional)</option><option>Leave</option><option>Week off</option></select>
        <small className="de-hint">Leave shows X, Week off shows W</small></F>
    </div></div>

    {declared ? <div className="panel de-declared"><b>{declared.declare === 'Leave' ? 'Leave' : 'Week off'}</b> declared for {date}{declared.by ? ' by ' + declared.by : ''}. Set Declare to None to enter activities.</div> : <div className="panel de-form">
      <div className="de-tabs" ref={tabsRef}>{acts.map(a => <button key={a} type="button" className={act === a ? 'on' : ''} onClick={() => { if (a === act) return; check.reset(); drafts.current[act] = f.fields; setF(o => ({ ...o, fields: drafts.current[a] || {} })); setAct(a); }}>{a}</button>)}</div>
      <div className="de-common"><div className="de-grid">
        <F label="Time from" req error={check.err('timeFrom')}><input value={from} placeholder="HH:MM" onChange={e => setF(o => ({ ...o, timeFrom: fmtTime(e.target.value) }))} /><small className="de-hint">Day starts {dayStart}</small></F>
        <F label="Time to" req error={check.err('timeTo')}><input value={f.timeTo} placeholder="HH:MM" onChange={e => setF(o => ({ ...o, timeTo: fmtTime(e.target.value) }))} autoFocus /></F>
        <F label="Worked at" req wide><div className="de-seg de-place">{places.map(p => <button type="button" key={p} className={f.place === p ? 'on' : ''} onClick={() => setF(o => ({ ...o, place: p }))}>{PLACE_ICONS[p]} {p}</button>)}</div></F>
        <F label="Worked hours"><div className={'de-hours' + (dur < 0 ? ' bad' : '')}><Clock />{dur < 0 ? 'Check the times' : hm(dur)}</div></F>
      </div></div>
      <div className="de-body">
        <h3 className="de-title">{act}{editId && <small> · editing {editId}</small>}</h3>
        {forms[act]}
        <fieldset className="de-box"><legend>Issue faced</legend><label className="de-q">Did you face any issue?</label>
          <Seg value={f.issue} options={['Yes', 'No']} onChange={v => setF(o => ({ ...o, issue: v || 'No' }))} />
          {f.issue === 'Yes' && <><textarea className={cls('issueText')} maxLength={500} value={f.issueText} placeholder="What was the issue? (required)" onChange={e => setF(o => ({ ...o, issueText: e.target.value }))} />{er('issueText')}</>}</fieldset>
      </div>
      <div className="de-foot"><small><kbd>Ctrl</kbd> + <kbd>S</kbd> to save</small><span className="de-gap" />
        <button className="btn primary" onClick={save}><Save />{editId ? 'Update' : 'Save'}</button>
        <button className="btn" onClick={clear}><Eraser />Clear</button>
        <button className="btn danger" disabled={!editId} onClick={del}><Trash2 />Delete</button>
        <button className="btn" onClick={() => ctx.go('dashboard')}><LogOut />Exit</button></div>
    </div>}

    <div className="panel de-day print-area">
      <div className="panel-head"><div><h3><ClipboardList />Entries for the day</h3><small>{uname} · {date} · {dayEntries.length} entr{dayEntries.length === 1 ? 'y' : 'ies'} · {hm(total)} worked</small></div>
        <div className="row-actions"><small className="de-hint">Select a row, then click Edit</small><button className="btn" disabled={!sel || !acts.includes((dayEntries.find(e => e.id === sel) || {}).activity)} onClick={() => startEdit(dayEntries.find(e => e.id === sel))}><Pencil />Edit</button></div></div>
      <div className="table-wrap"><table><thead><tr><th>Time from</th><th>Time to</th><th>Duration</th><th>Activity</th><th>Worked at</th><th>Details</th></tr></thead>
        <tbody>{dayEntries.length ? dayEntries.map(e => <tr key={e.id} className={'de-row' + (sel === e.id ? ' sel' : '')} onClick={() => setSel(e.id)} onDoubleClick={() => acts.includes(e.activity) && startEdit(e)}>
          <td>{e.timeFrom}</td><td>{e.timeTo}</td><td>{hm(e.minutes)}</td><td><b>{e.activity}</b></td><td>{e.place}</td><td className="de-det">{DETAILS(e)}</td></tr>)
          : <tr><td colSpan={6} className="empty"><b>No entries for this date yet</b><br /><small>Save your first activity above; it will appear here.</small></td></tr>}</tbody></table></div>
    </div>

    {act === 'Complaints' && <div className="panel de-day">
      <div className="panel-head"><div><h3><ClipboardList />Complaint entries</h3><small>All lab members, newest first</small></div><button className="btn" onClick={() => ctx.go('complaints')}>Open Complaints</button></div>
      <div className="table-wrap"><table><thead><tr><th>Entry date</th><th>Lab member</th><th>Complaint</th><th>Who gave complaint</th><th>Type of complaint</th><th>Given on</th><th>Sort out date</th><th>Status</th><th>Remarks</th></tr></thead>
        <tbody>{complaintRows.length ? complaintRows.map(e => <tr key={e.id}><td>{e.date}</td><td>{e.userName || e.user}</td><td>{e.fields.complaintId}</td><td><b>{e.fields.complaintBy}</b></td><td>{e.fields.complaintType}</td><td>{e.fields.complaintDate}</td><td>{e.fields.sortDate}</td><td>{e.fields.sortStatus}</td><td className="de-det">{e.fields.remarks || '—'}</td></tr>)
          : <tr><td colSpan={9} className="empty">No complaint entries yet.</td></tr>}</tbody></table></div></div>}
  </div>;
}

function MyEntries({ ctx, user, name, onPick }) {
  const { db } = ctx.state;
  const days = {};
  (db.dailyEntries || []).filter(e => e.user === user).forEach(e => { (days[e.date] = days[e.date] || { n: 0, m: 0 }); days[e.date].n++; days[e.date].m += e.minutes || 0; });
  (db.dayStatus || []).filter(x => x.user === user).forEach(x => { days[x.date] = { ...(days[x.date] || { n: 0, m: 0 }), declare: x.declare }; });
  const list = Object.keys(days).sort().reverse();
  return <Modal title={'Entries of ' + name} onClose={ctx.close}>
    {list.length ? <div className="table-wrap"><table><thead><tr><th>Date</th><th>Entries</th><th>Hours</th><th>Declared</th><th /></tr></thead>
      <tbody>{list.map(d => <tr key={d}><td>{d}</td><td>{days[d].n}</td><td>{hm(days[d].m)}</td><td>{days[d].declare === 'Leave' ? 'Leave' : days[d].declare === 'Week off' ? 'W' : ''}</td>
        <td><button className="btn" onClick={() => onPick(d)}>Open</button></td></tr>)}</tbody></table></div> : <div className="empty">No entries yet.</div>}
  </Modal>;
}

// Settings › Dropdown values (admin): the lists used by the Daily Entry page
const DD_LABELS = { colleges: 'Colleges / databases', depts: 'Departments', sections: 'Sections', yop: 'Year of passing (YOP)', courses: 'Courses (Course ID)',
  sessionTypes: 'Chapter / session types', materialTypes: 'Material types', fdTypes: 'Faculty Development types', travelModes: 'Modes of travel',
  othersHeadings: 'Others headings', issueNames: 'Issue names (Raise Complaint)',
  complaintLocations: 'Raise complaint locations', techPlaces: 'Tech support places', travelPurposes: 'Travel purposes', examTypes: 'Exam types (Exam Admit)' };

export function DropdownPanel({ ctx }) {
  const [err, setErr] = useState('');
  const dd = ctx.state.db.dropdowns || {};
  const [key, setKey] = useState('issueNames');
  const [text, setText] = useState((dd[key] || []).join('\n'));
  useEffect(() => { setText((dd[key] || []).join('\n')); setErr(''); }, [key, ctx.state]);
  const save = () => {
    const values = text.split('\n').map(v => v.trim()).filter(Boolean);
    const e = !values.length ? 'Enter at least one value' : values.some(v => v.length > 80) ? 'Each value can have at most 80 characters' : '';
    setErr(e); if (!e) ctx.run('PUT', 'dropdowns/' + key, { values });
  };
  return <div className="panel" style={{ marginTop: 16 }}><div className="panel-head"><h3><ListChecks />Dropdown values (Daily Entry)</h3><small>One value per line</small></div><div className="panel-body">
    <div className="field-row" style={{ marginBottom: 10 }}><select className="field" value={key} onChange={e => setKey(e.target.value)}>{Object.keys(DD_LABELS).map(k => <option key={k} value={k}>{DD_LABELS[k]} ({(dd[k] || []).length})</option>)}</select>
      <button className="btn primary" onClick={save}>Save list</button></div>
    <textarea className={'field' + (err ? ' bad' : '')} rows={8} style={{ width: '100%' }} value={text} onChange={e => setText(e.target.value)} />{err && <small className="f-err">{err}</small>}
  </div></div>;
}
