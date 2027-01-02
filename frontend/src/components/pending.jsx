import { Check, MessageSquareWarning, TriangleAlert } from 'lucide-react';
import { enc } from '../api';
import { Modal } from './ui';

// Work that is still waiting: complaints that are not solved, issues faced during an activity, and raised issues without a solution
export function pendingWork(db) {
  const complaints = (db.complaints || []).filter(c => c.status !== 'Solved').sort((a, b) => a.date.localeCompare(b.date));
  const issues = (db.dailyEntries || []).filter(e => !e.issueSolvedBy && (e.issue === 'Yes' || (e.activity === 'Raise Complaint' && !String(e.fields.solution || '').trim())))
    .sort((a, b) => a.date.localeCompare(b.date));
  return { complaints, issues, total: complaints.length + issues.length };
}
const issueText = e => [e.activity === 'Raise Complaint' ? [e.fields.issueName, e.fields.product || e.fields.prodLocation, e.fields.issueRemarks].filter(Boolean).join(' · ') : '', e.issue === 'Yes' ? e.issueText : ''].filter(Boolean).join(' · ');

export function PendingModal({ ctx }) {
  const { complaints, issues } = pendingWork(ctx.state.db);
  const solve = async e => { if (await ctx.run('POST', 'daily/' + enc(e.id) + '/solve') ) ctx.open(<PendingModal />); };
  return <Modal wide title="Pending issues and complaints" onClose={ctx.close} keepOpen foot={<><button className="btn" onClick={ctx.close}>Close</button><button className="btn primary" onClick={() => { ctx.close(); ctx.go('complaints'); }}>Open Complaints</button></>}>
    <h4 className="pend-h"><MessageSquareWarning />Pending complaints ({complaints.length})</h4>
    {complaints.length ? <div className="table-wrap"><table><thead><tr><th>Date</th><th>Given by</th><th>Type</th><th>Complaint</th><th>Status</th></tr></thead>
      <tbody>{complaints.map(c => <tr key={c.id}><td>{c.date}</td><td><b>{c.employee}</b></td><td>{c.type}</td><td className="de-det pre">{c.details.split('Complaint:').pop().trim()}</td><td><ComplaintTag s={c.status} /></td></tr>)}</tbody></table></div> : <p className="pend-none">No pending complaints.</p>}
    <h4 className="pend-h"><TriangleAlert />Pending issues ({issues.length})</h4>
    {issues.length ? <div className="table-wrap"><table><thead><tr><th>Date</th><th>Given by</th><th>Activity</th><th>Issue</th><th /></tr></thead>
      <tbody>{issues.map(e => <tr key={e.id}><td>{e.date}</td><td><b>{e.userName || e.user}</b></td><td>{e.activity}</td><td className="de-det">{issueText(e)}</td><td><button className="btn" onClick={() => solve(e)}><Check />Mark solved</button></td></tr>)}</tbody></table></div> : <p className="pend-none">No pending issues.</p>}
  </Modal>;
}

export const ComplaintTag = ({ s }) => <span className={'tag ' + ({ Solved: 'available', 'In progress': 'assigned' }[s] || 'repair')}>{s}</span>;
