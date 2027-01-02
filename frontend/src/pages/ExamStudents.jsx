import { useEffect, useMemo, useState } from 'react';
import { Download, Eye, FileSpreadsheet, GraduationCap, Plus, Save, Trash2, Upload, X } from 'lucide-react';
import { api, enc, readSheet } from '../api';
import { Empty, Modal, PageHead } from '../components/ui';
import { muted } from '../utils';
import { useCheck } from '../validate';
import { F, GrowSelect } from './DailyEntry';

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

// Students admitted for exams: the files saved from Daily Entry > Exam Admit and the lists added here
export function ExamStudents({ ctx }) {
  const { today, maxUpload } = ctx.state;
  const [list, setList] = useState(null), [heads, setHeads] = useState([]);
  const [flt, setFlt] = useState({ date: '', month: '', year: '', type: '', by: '' });
  const [f, setF] = useState({ examDate: today, examType: '' });
  const [mode, setMode] = useState('file'), [file, setFile] = useState(null), [rows, setRows] = useState([[]]), [busy, setBusy] = useState(false);
  useEffect(() => { api('GET', 'exams').then(r => { setList(r.records); setHeads(r.manual); }).catch(e => { setList([]); ctx.toast(e.message, true); }); }, []);
  const opts = k => [...new Set((list || []).map(k))].sort().reverse();
  const shown = useMemo(() => (list || []).filter(r => (!flt.date || r.examDate === flt.date) && (!flt.month || r.examDate.slice(5, 7) === flt.month) && (!flt.year || r.examDate.slice(0, 4) === flt.year) && (!flt.type || r.examType === flt.type) && (!flt.by || r.uploadedBy === flt.by)), [list, flt]);
  const filled = rows.filter(r => r.some(v => (v || '').trim()));
  const check = useCheck({ examDate: !f.examDate ? 'Exam date is required' : f.examDate > today ? 'Cannot be in the future' : '', examType: f.examType ? '' : 'Exam type is required',
    list: mode === 'file' ? (file ? '' : 'Choose the Excel file') : !filled.length ? 'Enter at least one student' : filled.some(r => !(r[0] || '').trim()) ? 'Student name is required on every row' : '' });
  const call = async (method, path, body) => { try { const r = await api(method, path, body); setList(r.records); ctx.toast(r.message); return true; } catch (e) { ctx.toast(e.message, true); return false; } };
  const save = async () => {
    if (busy || !check.ok()) return;
    setBusy(true);
    if (await call('POST', 'exams', { ...f, ...(mode === 'file' ? { file } : { students: filled.map(r => heads.map((_, i) => r[i] || '')) }) })) { setFile(null); setRows([[]]); check.reset(); }
    setBusy(false);
  };
  const cell = (i, j, v) => setRows(o => o.map((r, x) => { if (x !== i) return r; const n = heads.map((_, y) => r[y] || ''); n[j] = v; return n; }));
  const set = (k, v) => setFlt(o => ({ ...o, [k]: v }));
  const students = shown.reduce((n, r) => n + r.count, 0);
  const params = new URLSearchParams(Object.entries(flt).filter(([, v]) => v)).toString();
  return <>
    <PageHead title="Exam Students" text="Students admitted for exams in the center. Find any day, month or year, open it and download it as Excel.">
      {shown.length > 0 && <a className="btn primary" href={'/api/exams/export.xlsx' + (params ? '?' + params : '')}><Download />Download {params ? 'these' : 'all'} records</a>}
    </PageHead>
    <div className="panel"><div className="panel-head"><h3><GraduationCap />Add students</h3><div className="seg exam-mode">{[['file', 'Upload Excel file'], ['typed', 'Type the students']].map(([k, t]) => <button key={k} type="button" className={'seg-btn' + (mode === k ? ' active' : '')} onClick={() => { setMode(k); check.reset(); }}>{t}</button>)}</div></div>
      <div className="de-body"><div className="de-grid">
        <F label="Exam date" req error={check.err('examDate')}><input type="date" value={f.examDate} max={today} onChange={e => setF(o => ({ ...o, examDate: e.target.value }))} /></F>
        <F label="Exam type" req error={check.err('examType')}><GrowSelect ctx={ctx} list="examTypes" what="exam type" bad={!!check.err('examType')} value={f.examType} onChange={v => setF(o => ({ ...o, examType: v }))} /></F>
        {mode === 'file' ? <F label="Students file" req wide error={check.err('list')}><div className="de-grow"><label className="btn upload-btn"><Upload />Choose Excel file<input type="file" accept=".xlsx,.xlsm,.csv,.xls" className="sr-only" onChange={e => readSheet(e, maxUpload).then(x => x && setFile(x)).catch(x => ctx.toast(x.message, true))} /></label><span className="de-file">{file ? file.name : 'No file chosen'}</span></div>
          <small className="de-hint">Any columns are fine. The sheet needs one row of column names above the students.</small></F>
          : <F label="Students" req full error={check.err('list')}><div className="table-wrap exam-type"><table><thead><tr><th>No.</th>{heads.map((h, i) => <th key={h}>{h}{i === 0 && <span className="de-req"> *</span>}</th>)}<th /></tr></thead>
            <tbody>{rows.map((r, i) => <tr key={i}><td>{i + 1}</td>{heads.map((h, j) => <td key={h}><input aria-label={h + ' ' + (i + 1)} maxLength={120} value={r[j] || ''} onChange={e => cell(i, j, e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && i === rows.length - 1) setRows(o => [...o, []]); }} /></td>)}
              <td><button type="button" className="icon-btn" aria-label={'Remove row ' + (i + 1)} disabled={rows.length === 1} onClick={() => setRows(o => o.filter((_, x) => x !== i))}><X /></button></td></tr>)}</tbody></table></div>
            <div><button type="button" className="btn" onClick={() => setRows(o => [...o, []])}><Plus />Add student</button></div></F>}
      </div></div>
      <div className="de-foot"><span className="de-gap" /><button className="btn primary" disabled={busy} onClick={save}><Save />{busy ? 'Saving…' : 'Save'}</button></div></div>

    <div className="panel" style={{ marginTop: 16 }}><div className="toolbar"><div className="filters">
      <label className="exam-date">Date <input type="date" value={flt.date} max={today} onChange={e => set('date', e.target.value)} /></label>
      <select aria-label="Month" value={flt.month} onChange={e => set('month', e.target.value)}><option value="">All months</option>{MONTHS.map((m, i) => <option key={m} value={String(i + 1).padStart(2, '0')}>{m}</option>)}</select>
      <select aria-label="Year" value={flt.year} onChange={e => set('year', e.target.value)}><option value="">All years</option>{opts(r => r.examDate.slice(0, 4)).map(y => <option key={y}>{y}</option>)}</select>
      <select aria-label="Exam type" value={flt.type} onChange={e => set('type', e.target.value)}><option value="">All exam types</option>{opts(r => r.examType).map(y => <option key={y}>{y}</option>)}</select>
      <select aria-label="Uploaded by" value={flt.by} onChange={e => set('by', e.target.value)}><option value="">Uploaded by anyone</option>{opts(r => r.uploadedBy).map(y => <option key={y}>{y}</option>)}</select>
      {params && <button className="btn" onClick={() => setFlt({ date: '', month: '', year: '', type: '', by: '' })}><X />Clear</button>}
    </div><small style={{ color: 'var(--muted)' }}>{shown.length} record{shown.length === 1 ? '' : 's'} · {students} students</small></div>
      <div className="table-wrap"><table><thead><tr><th>Exam date</th><th>Exam type</th><th>File</th><th>Students</th><th>Uploaded by</th><th>Uploaded on</th><th>Actions</th></tr></thead>
        <tbody>{!list ? <Empty cols={7} text="Loading…" /> : shown.length ? shown.map(r => <tr key={r.id}><td><b>{r.examDate}</b></td><td>{r.examType}</td><td className="de-det">{r.name}<small style={muted}>{r.source === 'Typed' ? 'Typed on this page' : 'Uploaded file'}</small></td><td>{r.count}</td><td>{r.uploadedBy}</td><td>{r.uploadedOn}</td>
          <td><div className="row-actions"><button className="btn" onClick={() => ctx.open(<SheetModal ctx={ctx} rec={r} />)}><Eye />View</button><a className="btn" href={'/api/exams/' + r.id + '/file'}><Download />Download</a>
            {ctx.isAdmin && <button className="icon-btn" title="Delete" onClick={() => confirm('Delete ' + r.name + ' with ' + r.count + ' students? This cannot be undone.') && call('DELETE', 'exams/' + enc(r.id))}><Trash2 /></button>}</div></td></tr>)
          : <Empty cols={7} text={list.length ? 'No records match these filters.' : 'No exam students saved yet.'} />}</tbody></table></div></div>
  </>;
}

// The saved list as a sheet: letters on top, row numbers at the side
const letter = i => (i > 25 ? String.fromCharCode(64 + Math.floor(i / 26)) : '') + String.fromCharCode(65 + (i % 26));
function SheetModal({ ctx, rec }) {
  const [d, setD] = useState(null), [q, setQ] = useState(''), [err, setErr] = useState('');
  useEffect(() => { api('GET', 'exams/' + enc(rec.id)).then(r => setD(r.record)).catch(e => setErr(e.message)); }, []);
  const t = q.trim().toLowerCase();
  const rows = d ? d.rows.map((r, i) => [i + 2, r]).filter(([, r]) => !t || r.join(' ').toLowerCase().includes(t)) : [];
  return <Modal wide title={rec.examType + ' · ' + rec.examDate} onClose={ctx.close} keepOpen foot={<><small className="foot-left">{rec.count} students · uploaded by {rec.uploadedBy}</small><button className="btn" onClick={ctx.close}>Close</button><a className="btn primary" href={'/api/exams/' + rec.id + '/file'}><Download />Download</a></>}>
    <div className="sheet-bar"><span><FileSpreadsheet />{rec.name}</span><input className="field" placeholder="Search a student…" value={q} onChange={e => setQ(e.target.value)} /></div>
    {err ? <div className="notice bad">{err}</div> : !d ? <div className="empty">Loading…</div> : <div className="table-wrap sheet"><table><thead><tr><th />{d.columns.map((_, i) => <th key={i}>{letter(i)}</th>)}</tr></thead>
      <tbody><tr className="sheet-head"><th>1</th>{d.columns.map(c => <td key={c}>{c}</td>)}</tr>{rows.slice(0, 500).map(([n, r]) => <tr key={n}><th>{n}</th>{r.map((v, j) => <td key={j}>{String(v)}</td>)}</tr>)}</tbody></table></div>}
    {rows.length > 500 && <p className="de-hint">Showing the first 500 of {rows.length} rows. Search, or download the file for all of them.</p>}
  </Modal>;
}
