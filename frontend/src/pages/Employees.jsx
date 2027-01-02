import { Pencil, Plus, Trash2, Users } from 'lucide-react';
import { enc } from '../api';
import { EmployeeModal } from '../components/modals';
import { Empty, PageHead } from '../components/ui';

import { muted } from '../utils';

export function Employees({ ctx }) {
  const { db } = ctx.state;
  const del = p => { if (confirm('Remove ' + p.name + '?')) ctx.run('DELETE', 'employees/' + enc(p.id)); };
  return <>
    <PageHead title="Employees" text="Manage the people who can be assigned hardware. Locations are managed on the Locations page.">
      {ctx.state.employeesFrom ? null : <button className="btn primary" onClick={() => ctx.open(<EmployeeModal ctx={ctx} />)}><Plus />Add Employee</button>}
    </PageHead>
    <div className="panel"><div className="panel-head"><h3><Users />Employees</h3><small>{db.people.filter(p => !p.old).length} people</small></div>
      {ctx.state.employeesFrom && <div className="notice in-panel">These employees are shared with the Daily Entry Report app. Edit changes their department and contact details in both apps; add, rename or remove them in Daily Entry Report. People typed in AssetDesk earlier are marked Old and are not offered in new forms.</div>}
      <div className="table-wrap"><table><thead><tr><th>Employee</th><th>Department</th><th>Location</th><th>Actions</th></tr></thead>
        <tbody>{db.people.length ? db.people.map(p => <tr key={p.id}><td><strong className="link" onClick={() => ctx.go('employee', p.id)}>{p.name}</strong>{p.old && <> <span className="tag retired">Old</span></>}<small style={muted}>{p.id}</small></td><td>{p.dept || '—'}{p.role && <small style={muted}>{p.role}</small>}</td><td>{p.location || 'No location'}</td>
          <td><button className="icon-btn" onClick={() => ctx.open(<EmployeeModal ctx={ctx} id={p.id} />)}><Pencil /></button>{' '}{!p.src && <button className="icon-btn" onClick={() => del(p)}><Trash2 /></button>}</td></tr>) : <Empty cols={4} text="No employees added." />}</tbody></table></div></div>
  </>;
}
