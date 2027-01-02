import { useEffect, useState } from 'react';
import { CircleAlert, CircleCheck, UsersRound } from 'lucide-react';
import { api, enc } from '../api';

// Settings (admin): use the employees of the Daily Entry Report database instead of AssetDesk's own list
export function EmployeeSource({ ctx }) {
  const [d, setD] = useState(null);
  const [map, setMap] = useState({});
  const [busy, setBusy] = useState(false);
  const load = c => { setBusy(true); api('GET', 'employee-source' + (c ? '?collection=' + enc(c) : '')).then(r => { setD(r); setMap(r.fields || {}); }).catch(e => ctx.toast(e.message, true)).finally(() => setBusy(false)); };
  useEffect(() => load(), []);
  const save = async () => { setBusy(true); if (await ctx.run('PUT', 'employee-source', { collection: d.collection, fields: map })) load(); setBusy(false); };
  const off = async () => { if (confirm('Stop using the Daily Entry employees? AssetDesk then keeps the present list as its own.') && await ctx.run('PUT', 'employee-source', { off: true })) load(); };
  return <div className="panel" style={{ marginTop: 16 }}><div className="panel-head"><h3><UsersRound />Employees from Daily Entry Report</h3><small>{d ? (d.on ? 'On' : 'Off') + ' · database ' + d.db : 'Checking…'}</small></div><div className="panel-body">
    {d && d.error && <div className="notice bad"><CircleAlert />{d.error}</div>}
    {d && d.on && !d.error && <div className="notice good"><CircleCheck />AssetDesk uses these employees. Changes made in the Daily Entry app appear here within 5 minutes. Edit employee saves contact details to that database. Role is shown here but never changed there, because it decides what a person may do in both apps.</div>}
    {d && d.collections.length > 0 && <>
      <div className="de-grid"><div className="de-f wide"><label>Collection that holds the employees</label><select value={d.collection || ''} disabled={busy} onChange={e => load(e.target.value)}><option value="">Select</option>{d.collections.map(c => <option key={c}>{c}</option>)}</select></div>
        {d.available && d.labels.map(([k, l]) => <div className="de-f" key={k}><label>{l}{k === 'name' ? ' *' : ''}</label><select value={map[k] || ''} onChange={e => setMap(o => ({ ...o, [k]: e.target.value }))}><option value="">Not used</option>{d.available.map(f => <option key={f}>{f}</option>)}</select></div>)}</div>
      {d.sample && d.sample.length > 0 && <div className="table-wrap emp-sample"><table><thead><tr><th>Name</th><th>ID</th><th>Department</th><th>Designation</th><th>Branch</th></tr></thead>
        <tbody>{d.sample.map(p => <tr key={p.id}><td>{p.name}</td><td>{p.id}</td><td>{p.dept || '—'}</td><td>{p.role || '—'}</td><td>{p.branch || '—'}</td></tr>)}</tbody></table></div>}
      {d.sample && <p className="de-hint">{d.count} employees found with the saved or suggested fields. The first ones are shown above.</p>}
      <div className="row-actions" style={{ marginTop: 12 }}><button className="btn primary" disabled={busy || !d.collection || !map.name} onClick={save}>{d.on ? 'Save changes' : 'Use these employees'}</button>{d.on && <button className="btn" disabled={busy} onClick={off}>Turn off</button>}</div></>}
  </div></div>;
}
