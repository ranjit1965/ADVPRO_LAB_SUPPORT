import { useState } from 'react';
import { CircleAlert, CircleCheck, Download, FileSpreadsheet, Upload } from 'lucide-react';
import { api } from '../api';
import { Field, Modal } from './ui';

// Import an Excel sheet into a cupboard, a shelf or a box: choose the file, see every row checked, then add the good rows.
const COLUMNS = [['Item name', true, 'ADSL Modem'], ['Quantity', false, '5, 4 & 2, NA (empty = 1)'], ['Shelf', false, 'Shelf 1 (empty = same as the row above)'],
  ['Box', false, 'Cable box'], ['Product type', false, 'Router'], ['Brand, Model, Serial number', false, 'D-Link, DSL-2750U, SN-001'],
  ['Condition', false, 'Working, Not Working, New, Empty'], ['Remarks', false, 'n/w demo']];

export function ShelfImportModal({ ctx, cupboard, place }) {
  const { db } = ctx.state;
  const [target, setTarget] = useState(place || cupboard.id);
  const [register, setRegister] = useState(false);
  const [file, setFile] = useState(null);
  const [res, setRes] = useState(null); // the checked rows (dry run), or the final result
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState('');
  const kids = (pid, kind) => (db.storage || []).filter(x => x.parent === pid && x.kind === kind);
  const targets = [[cupboard.id, cupboard.name + ' (use the Shelf column of the sheet)'],
    ...kids(cupboard.id, 'shelf').flatMap(sh => [[sh.id, sh.name], ...kids(sh.id, 'box').map(bx => [bx.id, sh.name + ' / ' + bx.name])])];
  const done = res && !res.dryRun;

  const send = async (f, opt, dryRun) => {
    setBusy(dryRun ? 'Checking the rows…' : 'Adding…'); setErr('');
    try {
      const r = await api('POST', 'storage/import', { name: f.name, data: f.data, ...opt, dryRun });
      if (!dryRun) { ctx.apply(r); ctx.toast(r.message); }
      setRes(r);
    } catch (e) { setErr(e.message); if (dryRun) setRes(null); }
    setBusy('');
  };
  const pick = e => {
    const f = e.target.files[0]; e.target.value = '';
    if (!f) return;
    setRes(null); setFile(null);
    if (/\.xls$/i.test(f.name)) return setErr('This is an old .xls file. Open it in Excel, choose File > Save As > Excel Workbook (.xlsx), then upload that file.');
    if (!/\.(xlsx|xlsm|csv|json)$/i.test(f.name)) return setErr('Choose an Excel (.xlsx) or CSV file.');
    const max = ctx.state.maxUpload || 10 * 1024 * 1024;
    if (f.size > max) return setErr('The file is larger than ' + Math.round(max / 1048576) + ' MB.');
    const rd = new FileReader();
    rd.onerror = () => setErr('The file could not be read. Close it in Excel and try again.');
    rd.onload = () => { const x = { name: f.name, data: rd.result }; setFile(x); send(x, { target, register }, true); };
    rd.readAsDataURL(f);
  };
  // a different place or option changes which rows are valid, so the file is checked again
  const change = opt => {
    const next = { target, register, ...opt };
    setTarget(next.target); setRegister(next.register);
    if (file && !done) send(file, next, true);
  };

  return <Modal wide title={'Import from Excel: ' + cupboard.name} onClose={ctx.close} keepOpen foot={<>
    <a className="btn foot-left" href="/api/storage/template.xlsx"><Download />Download template</a>
    <button className="btn" onClick={ctx.close}>{done ? 'Close' : 'Cancel'}</button>
    {!done && <label className={'btn upload-btn' + (res ? '' : ' primary') + (busy ? ' disabled' : '')}><Upload />{file ? 'Choose another file' : 'Choose Excel file'}
      <input type="file" accept=".xlsx,.xlsm,.csv,.json,.xls" className="sr-only" disabled={!!busy} onChange={pick} /></label>}
    {res && !done && <button className="btn primary" disabled={!!busy || !res.good} onClick={() => send(file, { target, register }, false)}><FileSpreadsheet />Add {res.good} row{res.good === 1 ? '' : 's'}</button>}
  </>}>
    {!done && <div className="form-grid">
      <Field label="Put the items in *"><select value={target} disabled={!!busy} onChange={e => change({ target: e.target.value })}>{targets.map(([id, t]) => <option key={id} value={id}>{t}</option>)}</select></Field>
      {ctx.isAdmin && <Field label="Products list" hint={register ? 'Product type is needed on every row. A quantity of 5 makes 5 products.' : 'Rows are kept as items on the shelf only.'}>
        <label className="check-line"><input type="checkbox" checked={register} disabled={!!busy} onChange={e => change({ register: e.target.checked })} />Also add each row to the Products list with its own ID</label></Field>}
    </div>}
    {err && <div className="notice bad"><CircleAlert />{err}</div>}
    {busy && <div className="notice">{busy}</div>}
    {!res && !busy && <>
      <p className="import-intro">Row 1 of the sheet holds the column names. Only <b>Item name</b> is required. You will see every row checked before anything is saved.</p>
      <div className="table-wrap import-format"><table><thead><tr><th>Column</th><th>Example</th></tr></thead>
        <tbody>{COLUMNS.map(([c, req, ex]) => <tr key={c}><td><b>{c}</b>{req && <span className="req"> required</span>}</td><td>{ex}</td></tr>)}</tbody></table></div>
    </>}
    {res && <>
      <div className={'notice ' + (res.bad ? 'mixed' : 'good')}><CircleCheck /><span>{done ? <b>{res.message}.</b>
        : <><b>{res.good} of {res.rows.length} rows are ready to add</b> from {file.name}.{res.bad > 0 && ' ' + res.bad + ' will be skipped: correct them in Excel and import the file again, rows already added are not repeated.'}</>}
        {res.creates.length > 0 && <> {done ? 'Created' : 'Will create'}: {res.creates.join(', ')}.</>}
        {res.ignored.length > 0 && <> Columns not used: {res.ignored.join(', ')}.</>}</span></div>
      <div className="table-wrap import-rows"><table><thead><tr><th>Row</th><th>Item name</th><th>Quantity</th><th>Type</th><th>Place</th><th>Check</th></tr></thead>
        <tbody>{[...res.rows].sort((a, b) => !!b.error - !!a.error || a.row - b.row).slice(0, 300).map(r => <tr key={r.row} className={r.error ? 'row-bad' : ''}>
          <td>{r.row}</td><td>{r.name || '(empty)'}</td><td>{r.quantity}</td><td>{r.category || '—'}</td><td>{r.place || '—'}</td><td className="wrap">{r.error || (done ? 'Added' : 'Ready')}</td></tr>)}</tbody></table></div>
      {res.rows.length > 300 && <p className="import-intro">Showing the first 300 rows, problems first.</p>}
    </>}
  </Modal>;
}
