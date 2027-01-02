import { useEffect, useState } from 'react';
import { CalendarCheck, CalendarRange, Clock, Coffee, Download, GraduationCap, ListChecks, Printer } from 'lucide-react';
import { api } from '../api';
import { Empty, PageHead, Stat } from '../components/ui';
import { hm } from './DailyEntry';

// Monthly report of the daily entries: totals, hours per activity and a day by day sheet (X = leave, W = week off)
export function Monthly({ ctx }) {
  const [month, setMonth] = useState(ctx.state.today.slice(0, 7)), [user, setUser] = useState(''), [m, setM] = useState(null);
  useEffect(() => { let on = true; api('GET', 'monthly?month=' + month + '&user=' + encodeURIComponent(user)).then(r => on && setM(r)).catch(e => ctx.toast(e.message, true)); return () => { on = false; }; }, [month, user]);
  const ppl = m ? m.people : [], sum = k => ppl.reduce((n, p) => n + p[k], 0);
  const used = m ? m.activities.filter(a => ppl.some(p => p.byActivity[a])) : [];
  const days = m ? Array.from({ length: m.daysInMonth }, (_, i) => i + 1) : [];
  const sunday = d => new Date(m.month + '-' + String(d).padStart(2, '0') + 'T00:00:00').getDay() === 0;
  const title = new Date(month + '-01T00:00:00').toLocaleDateString('en-GB', { month: 'long', year: 'numeric' });
  return <div className="monthly">
    <PageHead title="Monthly Report" text={'Lab support daily entries · ' + title + (ctx.seesPeople ? '' : ' · ' + ctx.me.name)}>
      <button className="btn" onClick={() => window.print()}><Printer />Print</button><a className="btn primary" href={'/api/monthly.xlsx?month=' + month + '&user=' + encodeURIComponent(user)}><Download />Download Excel</a>
    </PageHead>
    <div className="panel no-print"><div className="toolbar"><div className="filters"><label className="exam-date">Month <input type="month" value={month} max={ctx.state.today.slice(0, 7)} onChange={e => e.target.value && setMonth(e.target.value)} /></label>
      {ctx.seesPeople && m && <select aria-label="Person" value={user} onChange={e => setUser(e.target.value)}><option value="">Everyone</option>{m.users.map(([u, n]) => <option key={u} value={u}>{n}</option>)}</select>}</div></div></div>
    {!m ? <div className="empty">Loading…</div> : <>
      <div className="stats five" style={{ marginTop: 16 }}>
        <Stat color="green" title="Days with entries" icon={<CalendarCheck />} value={sum('days')} foot={sum('leave') + ' leave · ' + sum('weekOff') + ' week off'} />
        <Stat color="blue" title="Activity hours" icon={<Clock />} value={hm(sum('performance'))} foot={'Total ' + hm(sum('minutes'))} />
        <Stat color="orange" title="Others hours" icon={<Coffee />} value={hm(sum('others'))} foot="Others and Raise Complaint" />
        <Stat color="blue" title="Classes" icon={<GraduationCap />} value={sum('classes')} foot={sum('students') + ' students taught'} />
        <Stat color="green" title="Complaints solved" icon={<ListChecks />} value={sum('solved')} foot={sum('issues') + ' issues faced'} />
      </div>
      <div className="panel"><div className="panel-head"><h3><CalendarRange />Day by day</h3><small>Hours per day · X = leave, W = week off</small></div>
        <div className="table-wrap month-grid"><table><thead><tr><th>Name</th>{days.map(d => <th key={d} className={sunday(d) ? 'sun' : ''}>{d}</th>)}<th>Total</th></tr></thead>
          <tbody>{ppl.map(p => <tr key={p.user}><th>{p.name}</th>{p.grid.map((v, i) => <td key={i} className={(sunday(i + 1) ? 'sun' : '') + (v === 'X' ? ' x' : v === 'W' ? ' w' : '')}>{typeof v === 'string' ? v : v ? +(v / 60).toFixed(2) : ''}</td>)}<td><b>{hm(p.minutes)}</b></td></tr>)}</tbody></table></div></div>
      <div className="panel" style={{ marginTop: 16 }}><div className="panel-head"><h3><ListChecks />Summary</h3><small>Activities used in {title}</small></div>
        <div className="table-wrap"><table><thead><tr><th>Name</th><th>Days</th><th>Leave</th><th>Week off</th><th>Total</th><th>Activity</th><th>Others</th><th>Students taught</th><th>Exam students</th><th>Complaints solved</th>{used.map(a => <th key={a}>{a}</th>)}</tr></thead>
          <tbody>{ppl.length ? ppl.map(p => <tr key={p.user}><td><b>{p.name}</b></td><td>{p.days}</td><td>{p.leave}</td><td>{p.weekOff}</td><td>{hm(p.minutes)}</td><td>{hm(p.performance)}</td><td>{hm(p.others)}</td><td>{p.students}</td><td>{p.examStudents}</td><td>{p.solved}</td>{used.map(a => <td key={a}>{p.byActivity[a] ? hm(p.byActivity[a]) : '—'}</td>)}</tr>) : <Empty cols={10} text="No people." />}</tbody></table></div></div>
    </>}
  </div>;
}
