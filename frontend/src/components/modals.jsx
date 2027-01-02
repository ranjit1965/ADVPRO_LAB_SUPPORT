import { useState } from 'react';
import { Camera, Check, Download, Upload, X } from 'lucide-react';
import { api, enc } from '../api';
import { Field, FileLink, Modal, Switch, useForm } from './ui';

import { STATUSES, TX_TYPES, WIPE } from '../utils';
import { amount, idCode, isDate, need, short, useCheck, whole } from '../validate';

export function ProductModal({ ctx, id }) {
  const { db, nextIds, store } = ctx.state;
  const x = db.assets.find(a => a.id === id) || {};
  const editing = !!id;
  const ct = c => db.catTypes[c] || 'Asset';
  const [mode, setMode] = useState('single');
  const [pcat, setPcat] = useState(x.category && ct(x.category) === 'Component' ? 'COMPONENT' : 'ASSET');
  const typesFor = pc => { const want = pc === 'COMPONENT' ? 'Component' : 'Asset'; const l = db.categories.filter(c => ct(c) === want); if (x.category && !l.includes(x.category) && ct(x.category) === want) l.push(x.category); return l; };
  const [f, setF, bind] = useForm({
    id: x.id || nextIds[pcat], category: x.category || typesFor(pcat)[0] || '', name: x.name, brand: x.brand, model: x.model, serial: x.serial,
    purchaseDate: x.purchaseDate, purchaseCost: x.purchaseCost || '', vendor: x.vendor, invoice: x.invoice, warrantyYears: Number(x.warrantyYears) || 0, notes: x.notes,
    location: x.location || store, status: x.status || 'Available', condition: x.condition || 'Working', employee: x.employee || '',
    quantity: 10, serials: '', invoiceFile: x.invoiceFile || null, photo: x.photo || null,
  });
  const [uploading, setUploading] = useState(false);
  const changeCat = pc => { setPcat(pc); setF(o => ({ ...o, category: typesFor(pc)[0] || '', id: editing ? o.id : nextIds[pc] })); };
  // warranty is a number of years counted from the purchase date (no end date to type)
  const stepYears = d => { if (d > 0 && !f.purchaseDate) return ctx.toast('Enter the purchase date first: the warranty starts from it', true);
    setF(o => ({ ...o, warrantyYears: Math.min(20, Math.max(0, (Number(o.warrantyYears) || 0) + d)) })); };
  const upload = (e, field = 'invoiceFile') => {
    const file = e.target.files[0]; e.target.value = '';
    if (!file) return;
    if (field === 'photo' && !/\.(png|jpe?g|webp|gif)$/i.test(file.name)) return ctx.toast('The photo must be an image (PNG, JPG, WEBP, GIF)', true);
    const maxB = ctx.state.maxUpload || 10 * 1024 * 1024;
    if (file.size > maxB) return ctx.toast('File is larger than ' + Math.round(maxB / 1048576) + ' MB', true);
    const rd = new FileReader();
    rd.onload = async () => { setUploading(true); try { const r = await api('POST', 'uploads', { name: file.name, data: rd.result }); setF(o => ({ ...o, [field]: r.file })); ctx.toast(field === 'photo' ? 'Photo added' : 'Invoice file attached'); } catch (err) { ctx.toast(err.message, true); } setUploading(false); };
    rd.readAsDataURL(file);
  };
  const bulk = !editing && mode === 'bulk';
  const qty = Math.max(0, parseInt(f.quantity, 10) || 0);
  const firstNum = parseInt(String(nextIds[pcat]).split('-')[1], 10), pre = pcat === 'COMPONENT' ? 'CMP-' : 'AST-';
  const lines = (f.serials || '').split('\n').map(v => v.trim()).filter(Boolean);
  const sameSerial = f.serial && db.assets.find(a => a.id !== id && (a.serial || '').toLowerCase() === f.serial.trim().toLowerCase());
  const check = useCheck({
    id: bulk || editing ? '' : idCode(f.id, 'ID') || (db.assets.some(a => a.id.toLowerCase() === f.id.trim().toLowerCase()) ? 'This ID is already used' : ''),
    category: need(f.category, 'Product type'), name: need(f.name, 'Product name'), brand: short(f.brand, 'Brand'), model: short(f.model, 'Model'),
    quantity: bulk ? whole(f.quantity, 'Quantity', 2, 500, true) : '',
    serial: bulk ? '' : short(f.serial, 'Serial number') || (sameSerial && f.serial !== x.serial ? 'Already used by ' + sameSerial.id + ' (' + sameSerial.name + ')' : ''),
    serials: !bulk ? '' : lines.length > qty ? lines.length + ' serial numbers for ' + qty + ' products' : new Set(lines.map(v => v.toLowerCase())).size < lines.length ? 'Each serial number must be different' : '',
    purchaseDate: f.warrantyYears > 0 && !f.purchaseDate ? 'Needed: the warranty starts from this date' : f.purchaseDate === x.purchaseDate ? '' : isDate(f.purchaseDate, 'Purchase date', { max: ctx.state.today }),
    purchaseCost: amount(f.purchaseCost, 'Purchase cost'), vendor: short(f.vendor, 'Vendor'), invoice: short(f.invoice, 'Invoice number'), notes: short(f.notes, 'Notes', 1000),
  });
  const err = check.err;
  const save = () => {
    if (uploading) return ctx.toast('Wait until the file has finished uploading', true);
    if (bulk) return ctx.run('POST', 'products/bulk', { ...f, pcat, serials: (f.serials || '').split('\n').map(v => v.trim()).filter(Boolean) });
    return ctx.run(editing ? 'PUT' : 'POST', editing ? 'products/' + enc(id) : 'products', { ...f, pcat });
  };
  const types = typesFor(pcat);
  const asks = !editing && !ctx.isAdmin;
  return <Modal title={editing ? 'Edit product' : asks ? 'Request new product' : 'Add product'} onClose={ctx.close} onSave={save} check={check} saveText={asks ? 'Send request' : bulk ? 'Add ' + qty + ' products' : 'Save'}>
    {asks && <div className="notice">Staff product additions go to an admin for approval. The product is added (with its ID) once an admin approves the request.</div>}
    {!editing && <div className="seg">{[['single', 'Single product'], ['bulk', 'Bulk (many of the same)']].map(([k, t]) => <button key={k} type="button" className={'seg-btn' + (mode === k ? ' active' : '')} onClick={() => setMode(k)}>{t}</button>)}</div>}
    <div className="form-grid">
      <Field label="Product category *"><div className="pcat-toggle">{['ASSET', 'COMPONENT'].map(c =>
        <label className="pcat-opt" key={c}><input type="radio" name="f-pcat" value={c} checked={pcat === c} onChange={() => changeCat(c)} /><span>{c === 'ASSET' ? 'Asset' : 'Component'}</span></label>)}</div></Field>
      {bulk ? <Field label="IDs (given automatically)"><input readOnly value={qty >= 2 ? pre + (firstNum) + ' to ' + pre + (firstNum + qty - 1) : '—'} /></Field>
        : <Field label={(pcat === 'COMPONENT' ? 'Component' : 'Asset') + ' ID *'} error={err('id')}><input {...bind('id')} readOnly={editing} /></Field>}
      <Field label="Product type *" error={err('category')}><select {...bind('category')}>{types.length ? types.map(c => <option key={c}>{c}</option>) : <option value="">No types — add one in Settings</option>}</select></Field>
      <Field label="Product name *" error={err('name')}><input {...bind('name')} placeholder={bulk ? 'e.g. Kingston 8GB DDR4 RAM' : 'e.g. Dell 24-inch Monitor'} /></Field>
      {bulk && <Field label="Quantity * (2–500)" error={err('quantity')}><input type="number" min="2" max="500" {...bind('quantity')} /></Field>}
      <Field label="Brand" error={err('brand')}><input {...bind('brand')} placeholder="e.g. Dell" /></Field>
      <Field label="Model" error={err('model')}><input {...bind('model')} /></Field>
      {bulk ? <Field label={'Serial numbers (optional, one per line, up to ' + qty + ')'} full error={err('serials')}><textarea {...bind('serials')} placeholder={'SN-0001\nSN-0002\n…'} /></Field>
        : <Field label="Serial number" error={err('serial')}><input {...bind('serial')} /></Field>}
      {!editing && <Field label="Condition"><Switch on={f.condition !== 'Not Working'} onChange={on => setF(o => ({ ...o, condition: on ? 'Working' : 'Not Working' }))} /></Field>}
      {editing && <>
        <Field label="Location *"><select {...bind('location')}>{[store, ...db.labs].map(l => <option key={l}>{l}</option>)}</select></Field>
        <Field label={<>Status <small style={{ fontWeight: 400, color: 'var(--muted)' }}>(Live = at a location, Assigned = with an employee; set automatically)</small></>}><select {...bind('status')}>{STATUSES.map(s => <option key={s}>{s}</option>)}</select></Field>
        <Field label="Condition *"><Switch on={f.condition !== 'Not Working'} onChange={on => setF(o => ({ ...o, condition: on ? 'Working' : 'Not Working' }))} /></Field>
      </>}
      <Field label={f.warrantyYears > 0 ? 'Purchase date *' : 'Purchase date'} error={err('purchaseDate')}><input type="date" max={ctx.state.today} {...bind('purchaseDate')} /></Field>
      <Field label={bulk ? 'Purchase cost per unit (₹)' : 'Purchase cost (₹)'} error={err('purchaseCost')}><input type="number" min="0" {...bind('purchaseCost')} /></Field>
      <Field label="Vendor / Supplier" error={err('vendor')}><input {...bind('vendor')} /></Field>
      <Field label="Invoice number" error={err('invoice')}><input {...bind('invoice')} /></Field>
      <Field label={<>Invoice file <small style={{ fontWeight: 400, color: 'var(--muted)' }}>(PDF or image, max {Math.round((ctx.state.maxUpload || 10485760) / 1048576)} MB)</small></>}>
        <div className="upload-row">{f.invoiceFile ? <><FileLink f={f.invoiceFile} /><button type="button" className="icon-btn" title="Remove file" onClick={() => setF(o => ({ ...o, invoiceFile: null }))}><X /></button></>
          : <label className="btn upload-btn"><Upload />{uploading ? 'Uploading…' : 'Upload invoice'}<input type="file" accept=".pdf,.png,.jpg,.jpeg,.webp,.gif" hidden disabled={uploading} onChange={upload} /></label>}</div></Field>
      <Field label={<>Product photo <small style={{ fontWeight: 400, color: 'var(--muted)' }}>(image, saved in MongoDB with the product)</small></>}>
        <div className="upload-row">{f.photo ? <><FileLink f={f.photo} thumb className="photo-prev" /><button type="button" className="icon-btn" title="Remove photo" onClick={() => setF(o => ({ ...o, photo: null }))}><X /></button></>
          : <label className="btn upload-btn"><Camera />{uploading ? 'Uploading…' : 'Add photo'}<input type="file" accept=".png,.jpg,.jpeg,.webp,.gif" hidden disabled={uploading} onChange={e => upload(e, 'photo')} /></label>}</div></Field>
      <Field label={<>Warranty <small style={{ fontWeight: 400, color: 'var(--muted)' }}>(starts on the purchase date)</small></>}>
        <div className="year-step"><button type="button" className="btn" title="1 year less" disabled={!f.warrantyYears} onClick={() => stepYears(-1)}>−1</button>
          <b>{f.warrantyYears ? f.warrantyYears + (f.warrantyYears === 1 ? ' year' : ' years') : 'No warranty'}</b>
          <button type="button" className="btn" title="1 year more" disabled={f.warrantyYears >= 20} onClick={() => stepYears(1)}>+1</button></div></Field>
      {editing && <Field label="Assigned employee (if applicable)"><select {...bind('employee')}><option value="">Not assigned</option>{db.people.filter(p => !p.old || p.name === f.employee).map(p => <option key={p.id}>{p.name}</option>)}</select></Field>}
      <Field label="Notes" full error={err('notes')}><textarea {...bind('notes')} /></Field>
      {editing && (x.addedBy || x.updatedBy) && <div className="form-group full"><small style={{ color: 'var(--muted)' }}>{x.addedBy ? 'Added by ' + x.addedBy + (x.addedOn ? ' on ' + x.addedOn : '') : ''}{x.updatedBy ? ' · last edited by ' + x.updatedBy : ''}</small></div>}
    </div>
  </Modal>;
}

export function AssignModal({ ctx, id, person }) {
  const { db, store, today } = ctx.state;
  const list = db.assets.filter(x => x.status !== 'Dead');
  const label = x => x.id + ' — ' + x.name + ' (' + x.status + ')';
  const pre = list.find(x => x.id === id);
  const [f, setF, bind] = useForm({ asset: pre ? label(pre) : '', action: 'Assign to employee', date: today, person: person || '', location: '', notes: '' });
  const find = v => { v = (v || '').trim().toLowerCase(); return list.find(x => label(x).toLowerCase() === v || x.id.toLowerCase() === v); };
  const a = find(f.asset), asg = f.action === 'Assign to employee', p = db.people.find(x => x.name === f.person), shift = f.action === 'Transfer location';
  const check = useCheck({ asset: a ? '' : f.asset.trim() ? 'Pick a device from the list' : 'Device is required', date: isDate(f.date, 'Effective date', { required: true }),
    person: asg ? need(f.person, 'Employee') : '', location: shift ? need(f.location, 'New location') || (a && f.location === a.location ? 'The device is already at this location' : '') : '', notes: short(f.notes, 'Notes', 1000) });
  const save = () => {
    return ctx.run('POST', 'assign', { assetId: a.id, action: f.action, person: f.person, location: f.location, date: f.date, notes: f.notes });
  };
  return <Modal title="Assign or shift device" onClose={ctx.close} onSave={save} check={check}>
    <div className="form-grid">
      <Field label="Device *" full error={check.err('asset')}><input {...bind('asset')} list="as-asset-list" autoComplete="off" placeholder="Type to search or pick a device from the list" />
        <datalist id="as-asset-list">{list.map(x => <option key={x.id} value={label(x)} />)}</datalist></Field>
      <Field label="Action"><select value={f.action} onChange={e => { const v = e.target.value; setF(o => ({ ...o, action: v, location: v === 'Return to store' ? store : '' })); }}>
        <option>Assign to employee</option><option>Transfer location</option><option>Return to store</option></select></Field>
      <Field label="Effective date *" error={check.err('date')}><input type="date" {...bind('date')} /></Field>
      {asg && <Field label="Employee *" full error={check.err('person')}><select {...bind('person')}><option value="">Select employee</option>{db.people.filter(x => !x.old || x.name === f.person).map(x => <option key={x.id}>{x.name}</option>)}</select></Field>}
      {a && <Field label="Previous location"><input readOnly value={a.location + (a.employee ? ' · with ' + a.employee : '')} /></Field>}
      {a && <Field label={shift ? 'New location *' : 'New location'} error={check.err('location')}>{asg ? <input readOnly value={p ? (p.location || store) : 'Select an employee'} />
        : <select {...bind('location')}><option value="">Select location</option>{[store, ...db.labs].map(l => <option key={l}>{l}</option>)}</select>}</Field>}
      <Field label="Reason / notes" full error={check.err('notes')}><textarea {...bind('notes')} placeholder="Optional notes" /></Field>
    </div>
  </Modal>;
}

export function TransactionModal({ ctx, index }) {
  const t = index !== undefined ? ctx.state.db.transactions[index] : {};
  const [f, , bind] = useForm({ type: t.type || TX_TYPES[0], date: t.date || ctx.state.today, item: t.item, quantity: t.quantity || 1, reference: t.reference, vendor: t.vendor, notes: t.notes });
  const types = TX_TYPES.includes(f.type) ? TX_TYPES : [f.type, ...TX_TYPES];
  const check = useCheck({ date: isDate(f.date, 'Date', { required: true, max: ctx.state.today }), item: need(f.item, 'Item name'), quantity: whole(f.quantity, 'Quantity', 1, 100000, true),
    reference: short(f.reference, 'Reference'), vendor: short(f.vendor, 'Vendor'), notes: short(f.notes, 'Notes', 1000) });
  const save = () => ctx.run(index !== undefined ? 'PUT' : 'POST', index !== undefined ? 'transactions/' + index : 'transactions', f);
  return <Modal title={index !== undefined ? 'Edit stock transaction' : 'New stock transaction'} onClose={ctx.close} onSave={save} check={check}>
    <div className="form-grid">
      <Field label="Transaction type *"><select {...bind('type')}>{types.map(x => <option key={x}>{x}</option>)}</select></Field>
      <Field label="Date *" error={check.err('date')}><input type="date" max={ctx.state.today} {...bind('date')} /></Field>
      <Field label="Item / asset name *" error={check.err('item')}><input {...bind('item')} placeholder="e.g. Wireless mouse" /></Field>
      <Field label="Quantity *" error={check.err('quantity')}><input type="number" min="1" {...bind('quantity')} /></Field>
      <Field label="Invoice / reference" error={check.err('reference')}><input {...bind('reference')} /></Field>
      <Field label="Vendor / source" error={check.err('vendor')}><input {...bind('vendor')} /></Field>
      <Field label="Notes" full error={check.err('notes')}><textarea {...bind('notes')} /></Field>
    </div>
  </Modal>;
}

export function MaintenanceModal({ ctx, id }) {
  const { db, today } = ctx.state;
  const m = db.maintenance.find(x => x.id === id) || {};
  const [f, , bind] = useForm({ assetId: m.assetId || (db.assets[0] || {}).id, issue: m.issue, date: m.date || today, vendor: m.vendor, cost: m.cost ?? 0, status: m.status || 'Open', resolution: m.resolution });
  const check = useCheck({ assetId: need(f.assetId, 'Asset'), issue: need(f.issue, 'Issue description', 500), date: isDate(f.date, 'Reported date', { required: true, max: today }),
    vendor: short(f.vendor, 'Vendor'), cost: amount(f.cost, 'Cost'), resolution: short(f.resolution, 'Resolution notes', 1000) });
  const save = () => ctx.run(id ? 'PUT' : 'POST', id ? 'maintenance/' + enc(id) : 'maintenance', f);
  return <Modal title={id ? 'Edit maintenance case' : 'Log maintenance / repair'} onClose={ctx.close} onSave={save} check={check}>
    <div className="form-grid">
      <Field label="Asset *" full error={check.err('assetId')}><select {...bind('assetId')}>{!f.assetId && <option value="">Select asset</option>}{db.assets.map(a => <option key={a.id} value={a.id}>{a.id} — {a.name}</option>)}</select></Field>
      <Field label="Issue description *" full error={check.err('issue')}><textarea {...bind('issue')} placeholder="Describe the fault or service required" /></Field>
      <Field label="Reported date *" error={check.err('date')}><input type="date" max={today} {...bind('date')} /></Field>
      <Field label="Vendor / technician" error={check.err('vendor')}><input {...bind('vendor')} /></Field>
      <Field label="Estimated / actual cost (₹)" error={check.err('cost')}><input type="number" min="0" {...bind('cost')} /></Field>
      <Field label="Status"><select {...bind('status')}><option>Open</option><option>In Progress</option><option>Resolved</option></select></Field>
      {id && <Field label="Resolution notes" full error={check.err('resolution')}><textarea {...bind('resolution')} placeholder="What was done to fix it" /></Field>}
    </div>
  </Modal>;
}

export function EmployeeModal({ ctx, id }) {
  const { db } = ctx.state;
  const p = db.people.find(x => x.id === id) || {};
  const [f, , bind] = useForm({ id: p.id, name: p.name, dept: p.dept, location: p.location || '', role: p.role, phone: p.phone, email: p.email, branch: p.branch });
  const shared = p.src ? (db.employeeSource || {}).fields || {} : null; // lives in the Daily Entry database
  const other = db.people.filter(x => x.id !== id);
  const same = (a, b) => (a || '').trim().toLowerCase() === (b || '').trim().toLowerCase();
  const check = useCheck(p.src ? { dept: shared.dept && f.dept !== p.dept ? need(f.dept, 'Department', 60) : '' } : { id: id ? '' : idCode(f.id, 'Employee ID') || (other.some(x => same(x.id, f.id)) ? 'This employee ID is already used' : ''),
    name: need(f.name, 'Full name', 80) || (other.some(x => same(x.name, f.name)) ? 'An employee with this name already exists' : ''), dept: need(f.dept, 'Department', 60) });
  const save = () => ctx.run(id ? 'PUT' : 'POST', id ? 'employees/' + enc(id) : 'employees', shared ? { ...f, was: p } : f);
  return <Modal title={id ? 'Edit employee' : 'Add employee'} onClose={ctx.close} onSave={save} check={check}>
    <div className="form-grid">
      <Field label="Employee ID *" error={check.err('id')}><input {...bind('id')} readOnly={!!id} placeholder="EMP004" /></Field>
      <Field label="Full name *" error={check.err('name')}><input {...bind('name')} readOnly={!!p.src} /></Field>
      <Field label="Department *" error={check.err('dept')}><input {...bind('dept')} readOnly={!!shared && !shared.dept} placeholder="IT / HR / Accounts" /></Field>
      {id ? <Field label="Location"><select {...bind('location')}><option value="">No location</option>{db.labs.map(l => <option key={l}>{l}</option>)}</select></Field>
        : <Field label="Location"><input readOnly value="None (a new employee has no location; set it later with Edit)" /></Field>}
      {shared && [['role', 'Designation / role'], ['phone', 'Phone'], ['email', 'Email'], ['branch', 'Branch / location in Daily Entry']].filter(([k]) => shared[k]).map(([k, l]) => <Field key={k} label={l}><input {...bind(k)} maxLength={120} /></Field>)}
      {shared && <p className="f-hint full">This employee is shared with the Daily Entry Report app. Your changes here are saved in its database too. Change the name or ID in that app.</p>}
    </div>
  </Modal>;
}

export function NameModal({ ctx, title, label, value, placeholder, onSave, max = 60 }) {
  const [v, setV] = useState(value || '');
  const check = useCheck({ v: need(v, label.replace(' *', '').replace(/ \(.*\)/, ''), max) });
  return <Modal title={title} onClose={ctx.close} onSave={() => onSave(v.trim())} check={check}>
    <div className="form-grid"><Field label={label} full error={check.err('v')}><input value={v} onChange={e => setV(e.target.value)} placeholder={placeholder} autoFocus /></Field></div>
  </Modal>;
}

export function SystemModal({ ctx, location, id }) {
  const { db } = ctx.state;
  const s = db.systems.find(x => x.id === id);
  const taken = new Set(db.systems.filter(x => !s || x.id !== s.id).flatMap(x => x.assetIds));
  const avail = db.assets.filter(a => a.location === location && !taken.has(a.id));
  const [name, setName] = useState(s ? s.name : 'Sys ' + (db.systems.filter(x => x.lab === location).length + 1));
  const [ids, setIds] = useState(s ? s.assetIds : []);
  const toggle = i => setIds(o => o.includes(i) ? o.filter(x => x !== i) : [...o, i]);
  const check = useCheck({ name: need(name, 'System name', 60) || (db.systems.some(x => x.lab === location && x.id !== id && x.name.toLowerCase() === name.trim().toLowerCase()) ? 'This location already has a system with this name' : '') });
  const save = () => ctx.run(s ? 'PUT' : 'POST', s ? 'systems/' + enc(s.id) : 'systems', { location, name, assetIds: ids });
  return <Modal title={s ? 'Edit system' : 'Add system'} onClose={ctx.close} onSave={save} check={check}>
    <div className="form-grid">
      <Field label="System name *" full error={check.err('name')}><input value={name} onChange={e => setName(e.target.value)} placeholder="e.g. Sys 1" /></Field>
      <Field label={'Components (hardware registered at ' + location + ', not already in another system)'} full>
        <div className="chk-list">{avail.length ? avail.map(a => <label className="chk" key={a.id}><input type="checkbox" checked={ids.includes(a.id)} onChange={() => toggle(a.id)} /><span>{a.name} <small>{a.category} · {a.id}</small></span></label>)
          : <div className="empty">No free hardware at this location. Use “Assign” to move products here first.</div>}</div></Field>
    </div>
  </Modal>;
}

export function WipeModal({ ctx, scopes }) {
  const [text, setText] = useState('');
  const picked = scopes.includes('all') ? WIPE.filter(x => x[0] === 'all') : WIPE.filter(x => scopes.includes(x[0]));
  const ok = text.trim().toLowerCase() === 'delete';
  return <Modal title={'Delete ' + picked.map(w => w[1].toLowerCase()).join(', ') + '?'} onClose={ctx.close}>
    <div className="notice" style={{ background: '#fff0f0', borderColor: '#f5cccc', color: '#b23b3b' }}>
      {picked.map(w => <div key={w[0]} style={{ marginBottom: 4 }}><b>{w[1]}:</b> {w[2]}</div>)}This cannot be undone. Download a backup first if you may need it.</div>
    <div className="form-grid"><Field label={<>Type <b>delete</b> to confirm</>} full><input value={text} onChange={e => setText(e.target.value)} placeholder="delete" autoFocus /></Field></div>
    <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 16 }}>
      <button className="btn danger-solid" disabled={!ok} onClick={() => ctx.run('POST', 'wipe', { scopes, confirm: text })}>Delete {picked.length} selected</button></div>
  </Modal>;
}

export function locationModal(ctx, old) {
  return <NameModal ctx={ctx} title={old ? 'Edit location' : 'Add location'} label="Location name *" value={old} placeholder="e.g. Computer Lab 3"
    onSave={v => ctx.run(old ? 'PUT' : 'POST', old ? 'locations/' + enc(old) : 'locations', { name: v }).then(ok => { if (ok && old && ctx.page === 'location') ctx.go('location', v.trim()); })} />;
}

export function UserModal({ ctx, user, onDone }) {
  const [f, , bind] = useForm({ username: user?.username || '', name: user?.name || '', role: user?.role || 'staff', password: '' });
  const pw = f.password;
  const check = useCheck({ username: user ? '' : need(f.username, 'Username', 30) || (/^[a-z0-9._-]{3,30}$/i.test(f.username.trim()) ? '' : '3 to 30 letters, numbers, dot, dash or underscore'),
    name: need(f.name, 'Display name', 80), password: !pw.trim() ? (user && !pw ? '' : 'Password is required') : pw.trim().length < 6 ? 'Password must have at least 6 characters' : '' });
  const save = async () => {
    try { const r = await api(user ? 'PUT' : 'POST', user ? 'users/' + enc(user.username) : 'users', f); onDone(r.users); ctx.close(); ctx.toast(r.message); }
    catch (e) { ctx.toast(e.message, true); }
  };
  return <Modal title={user ? 'Edit user' : 'Add user'} onClose={ctx.close} onSave={save} check={check}>
    <div className="form-grid">
      <Field label="Username *" error={check.err('username')}><input {...bind('username')} readOnly={!!user} placeholder="e.g. ravi" /></Field>
      <Field label="Display name * (shown in logs)" error={check.err('name')}><input {...bind('name')} placeholder="e.g. Ravi Kumar" /></Field>
      <Field label="Role"><select {...bind('role')}><option value="staff">Staff (no Manage section)</option><option value="admin">Admin (full access)</option></select></Field>
      <Field label={user ? 'New password (leave blank to keep)' : 'Password * (min 6 characters)'} error={check.err('password')}><input type="password" {...bind('password')} autoComplete="new-password" /></Field>
    </div>
  </Modal>;
}

// Import products from an Excel (.xlsx), JSON or CSV file: shows the format, a template and the result.
const IMPORT_COLS = [['Product name', 'Dell Latitude 5440', true], ['Product type', 'Laptop, Monitor, Mouse ...', true],
  ['Category (ASSET or COMPONENT)', 'ASSET (optional, worked out from the type)'], ['Brand', 'Dell'], ['Model', 'Latitude 5440'],
  ['Serial number', 'DL-LT-55120'], ['Purchase date (YYYY-MM-DD)', '2025-04-10 or 10/04/2025'], ['Purchase cost', '68500'],
  ['Vendor', 'Dell India'], ['Invoice number', 'INV-2291'], ['Warranty (years)', '3'], ['Condition (Working / Not Working)', 'Working'], ['Notes', '']];
const JSON_SAMPLE = `[
  { "name": "Dell Latitude 5440", "type": "Laptop", "brand": "Dell",
    "serial": "DL-LT-55120", "purchaseDate": "2025-04-10",
    "cost": 68500, "warrantyYears": 3, "condition": "Working" }
]`;

export function ImportModal({ ctx }) {
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const [tab, setTab] = useState('excel');
  const pick = e => {
    const file = e.target.files[0]; e.target.value = '';
    if (!file) return;
    if (!/\.(xlsx|xlsm|json|csv)$/i.test(file.name)) return ctx.toast('Choose an Excel (.xlsx), JSON or CSV file', true);
    const maxB = ctx.state.maxUpload || 10 * 1024 * 1024;
    if (file.size > maxB) return ctx.toast('File is larger than ' + Math.round(maxB / 1048576) + ' MB', true);
    const rd = new FileReader();
    rd.onload = async () => {
      setBusy(true);
      try { const r = await api('POST', 'products/import', { name: file.name, data: rd.result }); ctx.apply(r); setRes({ file: file.name, ...r }); }
      catch (err) { setRes({ file: file.name, error: err.message }); }
      setBusy(false);
    };
    rd.readAsDataURL(file);
  };
  return <Modal title="Import products" onClose={ctx.close} foot={<>
    <button className="btn" onClick={ctx.close}>Close</button>
    <label className={'btn primary upload-btn' + (busy ? ' disabled' : '')}><Upload />{busy ? 'Importing…' : 'Upload Excel / JSON file'}
      <input type="file" accept=".xlsx,.xlsm,.json,.csv" hidden disabled={busy} onChange={pick} /></label>
  </>}>
    {res && (res.error ? <div className="notice bad">{res.file}: {res.error}</div>
      : <div className="notice good"><b><Check />{res.message}</b> from {res.file}.
        {res.skipped && res.skipped.length > 0 && <div className="table-wrap import-skip"><table><thead><tr><th>Row</th><th>Product</th><th>Why it was skipped</th></tr></thead>
          <tbody>{res.skipped.map(x => <tr key={x.row}><td>{x.row}</td><td>{x.name || '—'}</td><td>{x.error}</td></tr>)}</tbody></table></div>}</div>)}
    <p className="import-intro">Each row becomes one product in Inventory{ctx.isAdmin ? '' : ' (as a request for the admin to approve)'}. Only <b>Product name</b> and <b>Product type</b> are required; a new product type is created if it does not exist yet. Column names are matched loosely (e.g. "Name", "Type", "Serial", "Cost").</p>
    <div className="seg import-tabs">{[['excel', 'Excel format'], ['json', 'JSON format']].map(([k, t]) => <button key={k} type="button" className={'seg-btn' + (tab === k ? ' active' : '')} onClick={() => setTab(k)}>{t}</button>)}</div>
    {tab === 'excel' ? <>
      <div className="table-wrap import-format"><table><thead><tr><th>Column (row 1 = headers)</th><th>Example</th></tr></thead>
        <tbody>{IMPORT_COLS.map(([c, ex, req]) => <tr key={c}><td><b>{c}</b>{req && <span className="req"> required</span>}</td><td>{ex}</td></tr>)}</tbody></table></div>
      <a className="btn" href="/api/products/template.xlsx"><Download />Download Excel template</a>
    </> : <pre className="json-sample">{JSON_SAMPLE}</pre>}
  </Modal>;
}
