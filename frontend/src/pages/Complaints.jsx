import { useState } from 'react';
import { CircleCheck, Clock, Download, Eraser, Hourglass, MessageSquareWarning, Pencil, Save, Trash2 } from 'lucide-react';
import { enc } from '../api';
import { ComplaintTag } from '../components/pending';
import { Empty, Field, Modal, PageHead, Stat, useForm } from '../components/ui';
import { muted } from '../utils';
import { need, useCheck } from '../validate';
import { F, Seg } from './DailyEntry';

const BY = ['Faculty', 'MIS', 'Admin', 'HR', 'Counsellor'], TYPES = ['Components', 'Devices', 'Inventory changes'], STATUS = ['Pending', 'In progress', 'Solved'];
const MARK = 'Complaint:';
const written = d => (d.includes(MARK) ? d.slice(d.indexOf(MARK) + MARK.length).trim() : d.trim());

// The employee's details and products as the first lines of the text box; what was already written below them stays
function fill(db, p, old) {
  const has = db.assets.filter(a => a.employee === p.name && a.status !== 'Dead').map(a => a.name + ' (' + a.id + ')');
  return [['Employee', p.name + ' (' + p.id + ')'], ['Department', p.dept], ['Designation', p.role], ['Branch', p.branch], ['Location', p.location], ['Phone', p.phone], ['Email', p.email],
    ['Products with them', has.slice(0, 10).join(', ') + (has.length > 10 ? ' and ' + (has.length - 10) + ' more' : '')]]
    .filter(([, v]) => v).map(([k, v]) => k + ': ' + v).join('\n') + '\n' + MARK + ' ' + written(old || '');
}

export function Complaints({ ctx }) {
  const { db, today } = ctx.state;
  const list = db.complaints || [];
  const blank = { raisedBy: '', employee: '', location: 'Center', type: '', details: '', date: today };
  const [f, setF] = useState(blank);
  const [editId, setEditId] = useState(null);
  const [q, setQ] = useState(''), [st, setSt] = useState(''), [ty, setTy] = useState('');
  const set = (k, v) => setF(o => ({ ...o, [k]: v }));
  const people = db.people.filter(p => !p.old).slice().sort((a, b) => a.name.localeCompare(b.name));
  const issues = (db.dailyEntries || []).filter(e => e.activity === 'Raise Complaint' && !e.issueSolvedBy).sort((a, b) => (b.date + b.timeFrom).localeCompare(a.date + a.timeFrom))
    .map(e => [e.date, e.fields.issueName, e.fields.product || e.fields.prodLocation, e.fields.issueRemarks, 'raised by ' + (e.userName || e.user)].filter(Boolean).join(' · '));
  const check = useCheck({ raisedBy: need(f.raisedBy, 'Raised by'), employee: need(f.employee, 'Employee name'), location: need(f.location, 'Location'), type: need(f.type, 'Type of complaint'),
    date: !f.date ? 'Complaint date is required' : f.date > today ? 'Cannot be in the future' : '', details: need(f.details, 'Complaint details', 2000) || (written(f.details) ? '' : 'Write what the complaint is after "' + MARK + '"') });
  const cls = k => (check.err(k) ? 'bad' : undefined);
  const clear = () => { setF(blank); setEditId(null); check.reset(); };
  const choose = name => { const p = people.find(x => x.name === name); setF(o => ({ ...o, employee: name, details: p ? fill(db, p, o.details) : o.details,
    raisedBy: o.raisedBy || BY.find(b => p && [p.role, p.dept].some(x => (x || '').toLowerCase().includes(b.toLowerCase()))) || '' })); };
  const save = async () => { if (check.ok() && await ctx.run(editId ? 'PUT' : 'POST', 'complaints' + (editId ? '/' + enc(editId) : ''), f)) clear(); };
  const edit = c => { check.reset(); setEditId(c.id); setF({ raisedBy: c.raisedBy, employee: c.employee, location: c.location, type: c.type, details: c.details, date: c.date }); window.scrollTo(0, 0); };
  const t = q.trim().toLowerCase();
  const rows = list.slice().reverse().filter(c => (!st || c.status === st) && (!ty || c.type === ty) && (!t || [c.id, c.employee, c.empId, c.dept, c.details, c.by, c.note].join(' ').toLowerCase().includes(t)));
  const n = s => list.filter(c => c.status === s).length;
  return <>
    <PageHead title="Complaints" text="Create a complaint for an employee and follow it until it is solved."><a className="btn" href="/api/reports/complaints.xlsx"><Download />Export Excel</a></PageHead>
    <div className="stats three"><Stat color="orange" title="Pending" icon={<Hourglass />} value={n('Pending')} foot="Not started yet" /><Stat color="blue" title="In progress" icon={<Clock />} value={n('In progress')} foot="Someone is working on it" /><Stat color="green" title="Solved" icon={<CircleCheck />} value={n('Solved')} foot="Closed complaints" /></div>
    <div className="panel"><div className="panel-head"><h3><MessageSquareWarning />{editId ? 'Edit complaint ' + editId : 'Create complaint'}</h3></div>
      <div className="de-body"><div className="de-grid">
        <F label="Employee name" req wide error={check.err('employee')}><select className={cls('employee')} value={f.employee} onChange={e => choose(e.target.value)}><option value="">Select ({people.length})</option>{people.map(p => <option key={p.id} value={p.name}>{p.name}{p.dept ? ' · ' + p.dept : ''}</option>)}{f.employee && !people.some(p => p.name === f.employee) && <option>{f.employee}</option>}</select>
          {ctx.isAdmin && !ctx.state.employeesFrom && <small className="de-hint">To see the real employees, turn on “Employees from Daily Entry Report” in Settings.</small>}</F>
        <F label="Raised by" req error={check.err('raisedBy')}><select className={cls('raisedBy')} value={f.raisedBy} onChange={e => set('raisedBy', e.target.value)}><option value="">Select</option>{BY.map(b => <option key={b}>{b}</option>)}</select></F>
        <F label="Complaint date" req error={check.err('date')}><input type="date" className={cls('date')} value={f.date} max={today} onChange={e => set('date', e.target.value)} /></F>
        <F label="Raised complaint location" req wide error={check.err('location')}><Seg bad={!!check.err('location')} value={f.location} options={['Center', 'College']} onChange={v => set('location', v)} /></F>
        <F label="Type of complaint" req wide error={check.err('type')}><Seg bad={!!check.err('type')} value={f.type} options={TYPES} onChange={v => set('type', v)} /></F>
        {issues.length > 0 && <F label="Copy from a raised complaint (optional)" full><select value="" onChange={e => e.target.value && set('details', (f.details.includes(MARK) ? f.details.slice(0, f.details.indexOf(MARK)) : '') + MARK + ' ' + [written(f.details), e.target.value].filter(Boolean).join('\n'))}><option value="">Select one saved in Daily Entry, Raise Complaint</option>{issues.map((x, i) => <option key={i}>{x}</option>)}</select></F>}
        <F label="Complaint details" req full note={f.details.length + '/2000'} error={check.err('details')}><textarea className={'tall ' + (cls('details') || '')} maxLength={2000} value={f.details} placeholder="Choose the employee: their details are filled in here. Then write the complaint." onChange={e => set('details', e.target.value)} /></F>
      </div></div>
      <div className="de-foot"><span className="de-gap" /><button className="btn primary" onClick={save}><Save />{editId ? 'Update' : 'Save complaint'}</button><button className="btn" onClick={clear}><Eraser />{editId ? 'Cancel' : 'Clear'}</button></div></div>

    <div className="panel" style={{ marginTop: 16 }}><div className="toolbar"><div className="filters"><div className="search"><input placeholder="Search name, ID, complaint..." value={q} onChange={e => setQ(e.target.value)} /></div>
      <select value={st} onChange={e => setSt(e.target.value)}><option value="">All statuses</option>{STATUS.map(s => <option key={s}>{s}</option>)}</select>
      <select value={ty} onChange={e => setTy(e.target.value)}><option value="">All types</option>{TYPES.map(s => <option key={s}>{s}</option>)}</select></div><small style={{ color: 'var(--muted)' }}>{rows.length} complaint{rows.length === 1 ? '' : 's'}</small></div>
      <div className="table-wrap"><table><thead><tr><th>Given on</th><th>Who gave complaint</th><th>Raised by</th><th>Location</th><th>Type</th><th>Complaint</th><th>Sort out date</th><th>Status</th><th>Actions</th></tr></thead>
        <tbody>{rows.length ? rows.map(c => <tr key={c.id}><td>{c.date}<small style={muted}>{c.id}</small></td><td><b>{c.employee}</b><small style={muted}>{[c.empId, c.dept].filter(Boolean).join(' · ')}</small></td><td>{c.raisedBy}</td><td>{c.location}</td><td>{c.type}</td>
          <td className="de-det" title={c.details}>{written(c.details)}{c.note && <small style={muted}>Remarks: {c.note}</small>}</td><td>{c.sortDate || '—'}</td><td><ComplaintTag s={c.status} />{c.solvedBy && <small style={muted}>by {c.solvedBy}</small>}</td>
          <td><div className="row-actions"><button className="btn" onClick={() => ctx.open(<StatusModal ctx={ctx} c={c} />)}>Update status</button>{(ctx.isAdmin || c.byUser === ctx.me.username) && <button className="icon-btn" title="Edit" onClick={() => edit(c)}><Pencil /></button>}
            {ctx.isAdmin && <button className="icon-btn" title="Delete" onClick={() => confirm('Delete complaint ' + c.id + '?') && ctx.run('DELETE', 'complaints/' + enc(c.id))}><Trash2 /></button>}</div></td></tr>)
          : <Empty cols={9} text={list.length ? 'Nothing matches.' : 'No complaints yet.'} />}</tbody></table></div></div>
  </>;
}

function StatusModal({ ctx, c }) {
  const { today } = ctx.state;
  const [f, setF, bind] = useForm({ status: c.status, sortDate: c.sortDate || '', note: c.note || '' });
  const done = f.status === 'Solved';
  const check = useCheck({ sortDate: done && !f.sortDate ? 'The date it was solved is required' : f.sortDate && f.sortDate < c.date ? 'Cannot be before the complaint date' : done && f.sortDate > today ? 'Cannot be in the future' : '' });
  return <Modal title={c.id + ' · ' + c.employee} onClose={ctx.close} check={check} onSave={() => ctx.run('POST', 'complaints/' + enc(c.id) + '/status', f)}>
    <p className="pre comp-text">{c.details}</p>
    <div className="form-grid"><Field label="Status *"><select value={f.status} onChange={e => setF(o => ({ ...o, status: e.target.value, sortDate: e.target.value === 'Solved' && (!o.sortDate || o.sortDate > today) ? today : o.sortDate }))}>{STATUS.map(s => <option key={s}>{s}</option>)}</select></Field>
      <Field label={done ? 'Solved on *' : 'Will be solved by'} error={check.err('sortDate')}><input type="date" {...bind('sortDate')} min={c.date} max={done ? today : undefined} /></Field>
      <Field label="Remarks" full><textarea maxLength={500} {...bind('note')} /></Field></div>
  </Modal>;
}
