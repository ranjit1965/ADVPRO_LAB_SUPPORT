import { ArrowLeft, ArrowLeftRight, Boxes, History as HistoryIcon, Pencil } from 'lucide-react';
import { DeviceTable, History } from '../components/devices';
import { AssignModal, EmployeeModal } from '../components/modals';
import { PageHead } from '../components/ui';

export function EmployeeDetail({ ctx }) {
  const { db } = ctx.state;
  const p = db.people.find(x => x.id === ctx.sel);
  if (!p) return <div className="empty">Employee not found.</div>;
  const devs = db.assets.filter(a => a.employee === p.name);
  const hist = db.movements.filter(m => [m.from, m.to].some(s => (s || '').split(' · ')[0] === p.name)).reverse();
  return <>
    <button className="btn back" onClick={() => ctx.go('people')}><ArrowLeft />Back to employees</button>
    <PageHead title={p.name} text={p.id + ' · ' + (p.dept || 'No department') + ' · ' + (p.location || 'No location')}>
      <button className="btn" onClick={() => ctx.open(<EmployeeModal ctx={ctx} id={p.id} />)}><Pencil />Edit employee</button>
      <button className="btn primary" onClick={() => ctx.open(<AssignModal ctx={ctx} person={p.name} />)}><ArrowLeftRight />Assign device</button>
    </PageHead>
    <div className="panel"><div className="panel-head"><h3><Boxes />Assigned devices</h3><small>{devs.length} device{devs.length === 1 ? '' : 's'}</small></div><DeviceTable ctx={ctx} list={devs} /></div>
    <div className="panel" style={{ marginTop: 16 }}><div className="panel-head"><h3><HistoryIcon />Assignment &amp; movement history</h3><small>Assignments, returns and transfers for {p.name}</small></div><div className="panel-body"><History ctx={ctx} list={hist} /></div></div>
  </>;
}
