import { CalendarClock, CircleCheck, ClipboardList, Pencil, Plus, Trash2, Wrench } from 'lucide-react';
import { enc } from '../api';
import { MaintenanceModal } from '../components/modals';
import { DeviceLink, Empty, PageHead, Stat } from '../components/ui';
import { money, muted, underWarranty } from '../utils';

export function Maintenance({ ctx }) {
  const { db, stats } = ctx.state;
  const work = (db.dailyEntries || []).filter(e => e.activity === 'Lab Maintenance').sort((a, b) => (b.date + b.timeFrom).localeCompare(a.date + a.timeFrom));
  const del = m => { if (confirm('Delete maintenance record?')) ctx.run('DELETE', 'maintenance/' + enc(m.id)); };
  return <>
    <PageHead title="Maintenance & Warranty" text="Monitor service requests, repairs, warranty dates and equipment downtime.">
      <button className="btn primary" onClick={() => ctx.open(<MaintenanceModal ctx={ctx} />)}><Plus />Log Maintenance</button>
    </PageHead>
    <div className="stats three">
      <Stat color="orange" title="Open repair cases" icon={<Wrench />} value={stats.maintOpen} foot="Awaiting service or resolution" />
      <Stat color="blue" title="Warranty expiring soon" icon={<CalendarClock />} value={stats.warrantySoon} foot="Within the next 60 days" />
      <Stat color="green" title="Resolved cases" icon={<CircleCheck />} value={stats.maintDone} foot="Completed maintenance records" />
    </div>
    <div className="panel"><div className="panel-head"><h3><Wrench />Maintenance register</h3><small>Service and repair log</small></div>
      <div className="table-wrap"><table><thead><tr><th>Asset</th><th>Issue</th><th>Reported date</th><th>Vendor / Technician</th><th>Cost</th><th>Status</th><th>Staff</th><th>Actions</th></tr></thead>
        <tbody>{db.maintenance.length ? db.maintenance.slice().reverse().map(m => { const a = db.assets.find(x => x.id === m.assetId); return <tr key={m.id}>
          <td>{a?.name || m.assetId}<small style={muted}>{m.assetId}</small></td><td>{m.issue}</td><td>{m.date}</td><td>{m.vendor || '—'}</td><td>{money(m.cost)}</td>
          <td><span className={'tag ' + (m.status === 'Resolved' ? 'available' : 'repair')}>{m.status}</span></td>
          <td className="staff-cell">{m.by ? <div>Logged: <b>{m.by}</b></div> : '—'}{m.updatedBy && <div>Edited: <b>{m.updatedBy}</b></div>}{m.resolvedBy && <div>Resolved: <b>{m.resolvedBy}</b></div>}</td>
          <td><button className="btn" onClick={() => m.status !== 'Resolved' && ctx.run('POST', 'maintenance/' + enc(m.id) + '/resolve')}>{m.status === 'Resolved' ? 'Resolved' : 'Mark resolved'}</button>{' '}
            <button className="icon-btn" onClick={() => ctx.open(<MaintenanceModal ctx={ctx} id={m.id} />)}><Pencil /></button>{' '}<button className="icon-btn" onClick={() => del(m)}><Trash2 /></button></td></tr>; })
          : <Empty cols={8} text="No maintenance cases logged." />}</tbody></table></div></div>
    <div className="panel" style={{ marginTop: 16 }}><div className="panel-head"><h3><ClipboardList />Lab maintenance work</h3><small>From Daily Entry, Lab Maintenance</small></div>
      <div className="table-wrap"><table><thead><tr><th>Date</th><th>Done by</th><th>Place</th><th>Work</th><th>Products</th><th>Remarks</th></tr></thead>
        <tbody>{work.length ? work.map(e => <tr key={e.id}><td>{e.date}</td><td>{e.userName || e.user}</td><td>{e.fields.maintPlace}</td><td><span className="tag assigned">{e.fields.maintWork}</span></td>
          <td className="de-det">{e.fields.maintProducts.split('; ').map(x => { const a = db.assets.find(y => x === y.name + ' (' + y.id + ')'); return <div key={x}>{a ? <DeviceLink a={a}>{x}</DeviceLink> : x}{a && a.warrantyYears ? <small style={muted}>{underWarranty(a) ? 'Under warranty' : 'Warranty over'}</small> : null}</div>; })}</td><td className="de-det">{e.fields.remarks || '—'}</td></tr>)
          : <Empty cols={6} text="No lab maintenance recorded yet." />}</tbody></table></div></div>
  </>;
}
