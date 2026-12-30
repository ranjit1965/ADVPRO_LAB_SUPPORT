import { Activity, ArrowLeftRight, Boxes, ChartColumn, CircleCheck, CircleX, Download, FilePlus2, Mail, MapPin, PackagePlus, Plus, TriangleAlert, Undo2, UserCheck, Wrench } from 'lucide-react';
import { dmy } from '../components/shell';
import { ProductModal } from '../components/modals';
import { AssetName, By, Empty, PageHead, Stat, StatusTag } from '../components/ui';

export function Dashboard({ ctx }) {
  const { db, stats, logs } = ctx.state;
  const mx = Math.max(1, ...stats.chart.map(c => Math.max(c.received, c.assigned)));
  const h = new Date().getHours(), greeting = 'Good ' + (h < 12 ? 'morning' : h < 17 ? 'afternoon' : 'evening');
  const byId = id => db.assets.find(x => x.id === id);
  return <>
    {ctx.isAdmin && ctx.pendingRequests > 0 && <div className="notice req-notice" onClick={() => ctx.go('requests')}><Mail />{ctx.pendingRequests} product request{ctx.pendingRequests === 1 ? '' : 's'} from staff waiting for your approval. <b>Review →</b></div>}
    <PageHead title={greeting + ', ' + ctx.me.name} text={[dmy(ctx.state.today), ctx.isAdmin ? 'Admin' : 'Staff', ctx.me.username].join(' · ')}>
      {ctx.isAdmin && <a className="btn" href="/api/reports/assets.xlsx"><Download />Export Excel</a>}<button className="btn" onClick={() => ctx.open(<ProductModal ctx={ctx} />)}><Plus />Add Product</button><button className="btn primary" onClick={() => ctx.go('daily')}><FilePlus2 />New daily entry</button>
    </PageHead>
    <div className="stats" style={{ gridTemplateColumns: 'repeat(3,minmax(0,1fr))' }}>
      <Stat color="blue" title="Total assets" icon={<Boxes />} value={stats.total} foot={stats.assets + ' assets · ' + stats.components + ' components'} />
      <Stat color="green" title="Working" icon={<CircleCheck />} value={stats.working} foot="In working condition" />
      <Stat color="red" title="Not working" icon={<TriangleAlert />} value={stats.notWorking} foot="Faulty, under repair or dead" />
    </div>
    <div className="stats" style={{ gridTemplateColumns: 'repeat(5,minmax(0,1fr))' }}>
      <Stat color="green" title="Available" icon={<CircleCheck />} value={stats.byStatus.Available} foot="In inventory, ready to use" />
      <Stat color="blue" title="Live" icon={<MapPin />} value={stats.byStatus.Live} foot="In use at locations" />
      <Stat color="orange" title="Assigned" icon={<UserCheck />} value={stats.byStatus.Assigned} foot="Currently with employees" />
      <Stat color="red" title="Repair" icon={<Wrench />} value={stats.byStatus.Repair} foot="Under maintenance" />
      <Stat color="blue" title="Dead" icon={<CircleX />} value={stats.byStatus.Dead} foot="Retired / written off" />
    </div>
    <div className="grid-two">
      <div className="panel"><div className="panel-head"><h3><ChartColumn />Asset movement</h3><small>Last 7 months</small></div><div className="panel-body">
        <div className="chart">{stats.chart.map((m, i) => <div className="bar-wrap" key={i}><div style={{ display: 'flex', alignItems: 'flex-end', gap: 4, height: '100%', width: '100%', justifyContent: 'center' }}>
          <div className="bar" title={m.received + ' received'} style={{ height: Math.max(m.received ? 4 : 1, m.received / mx * 90) + '%' }} />
          <div className="bar alt" title={m.assigned + ' assigned'} style={{ height: Math.max(m.assigned ? 4 : 1, m.assigned / mx * 90) + '%' }} /></div><div className="bar-label">{m.label}</div></div>)}</div>
        <div className="legend"><span><i className="dot" style={{ background: 'var(--blue)' }} />Stock received</span><span><i className="dot" style={{ background: '#6b9a3a' }} />Assigned</span></div></div></div>
      <div className="panel"><div className="panel-head"><h3><Activity />Recent activity</h3><small>Latest updates</small></div><div className="panel-body"><div className="activity-list">
        {logs.length ? logs.slice(0, 5).map((e, i) => { const a = byId(e.id); return <div className="activity" key={i}><div className="activity-ico">{e.k === 'Maintenance' ? <Wrench /> : /Purchase|Added/.test(e.event) ? <Plus /> : /Return/.test(e.event) ? <Undo2 /> : <ArrowLeftRight />}</div>
          <div><strong>{e.event} · {a ? a.name : (e.item || e.id || '')}</strong><p>{e.k === 'Movement' ? e.move + (e.info ? ' · ' + e.info : '') : (e.info || 'Inventory log recorded')}</p><time>{e.date} <By name={e.by} /></time></div></div>; })
          : <div className="empty">No activity recorded yet.</div>}</div></div></div>
    </div>
    <div className="panel"><div className="panel-head"><h3><PackagePlus />Recently added products</h3><button className="btn" onClick={() => ctx.go('assets')}>View all →</button></div>
      <div className="table-wrap"><table><thead><tr><th>Product</th><th>ID</th><th>Category</th><th>Location</th><th>Status</th></tr></thead>
        <tbody>{db.assets.length ? [...db.assets].slice(-5).reverse().map(x => <tr key={x.id}><td><AssetName a={x} /></td><td>{x.id}</td><td>{x.category}</td><td>{x.location}</td><td><StatusTag s={x.status} /></td></tr>) : <Empty cols={5} text="No products added." />}</tbody></table></div></div>
  </>;
}
