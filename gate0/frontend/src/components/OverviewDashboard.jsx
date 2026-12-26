import React, { useState } from 'react';
import { ArrowRight, CheckCircle2, Clock, RefreshCw, ShieldAlert, Calendar, PhoneCall } from 'lucide-react';
import { getCallDate, isCallOnDate } from '../utils';

const dateKey = (offset = 0) => {
  const d = new Date(); d.setDate(d.getDate() + offset);
  return [d.getFullYear(), String(d.getMonth() + 1).padStart(2,'0'), String(d.getDate()).padStart(2,'0')].join('-');
};
const displayDay = key => new Date(key + 'T12:00:00').toLocaleDateString('en-IN',{weekday:'short',day:'numeric'});
const completed = call => ['Completed','Callback Done'].includes(call.status) || call.disposition === 'Weather Delivered';
const pending = call => (call.callback_status === 'pending' || ['Callback Scheduled','Callback Requested'].includes(call.status)) && call.scheduled_callback_time;
const Card = ({ title, action, children, className = '' }) => <section className={'dashboard-card '+className}><div className="dashboard-card-heading"><h2>{title}</h2>{action}</div>{children}</section>;
const LinkButton = ({ children, onClick }) => <button className="dashboard-text-button" onClick={onClick}>{children}<ArrowRight size={14}/></button>;

export function OverviewDashboard({ calls, metrics, period, onPeriod, onDrill, onNavigate, onSelectCall, onRefresh, refreshing, connected }) {
  const days = Array.from({length:7}, (_, i) => {
    const key = dateKey(i-6);
    const records = calls.filter(c => getCallDate(c) && isCallOnDate(getCallDate(c), key));
    return { key, total: records.length, completed: records.filter(completed).length };
  });
  const max = Math.max(1, ...days.map(d => d.total));
  const total = metrics.totalCalls || 0;
  const done = metrics.completedCallsCount || 0;
  const callbacks = metrics.callbacksCallsCount || 0;
  const unanswered = metrics.unansweredCallsCount || 0;
  const attention = metrics.needsAttentionCallsCount || 0;
  const rows = calls.filter(c => getCallDate(c) && (isCallOnDate(getCallDate(c), dateKey()) || (period === 'twoDays' && isCallOnDate(getCallDate(c), dateKey(-1))))).sort((a,b) => String(b.created_at || b.call_timestamp || '').localeCompare(String(a.created_at || a.call_timestamp || ''))).slice(0,5);
  const val = n => connected ? n : '—';
  return <>
    <div className="dashboard-overview-toolbar"><p>Track farmer outreach, follow-ups and call performance.</p><div className="dashboard-actions"><div className="dashboard-segments">{[['today','Today'],['twoDays','Last 2 days']].map(([id,label])=><button key={id} aria-pressed={period===id} onClick={()=>onPeriod(id)}>{label}</button>)}</div><button className="dashboard-control" aria-label="Refresh dashboard" title="Refresh dashboard" disabled={refreshing || !connected} onClick={onRefresh}><RefreshCw size={16} className={refreshing?'animate-spin':''}/></button></div></div>
    <div className="dashboard-overview-grid">
      <Card title="Call activity" action={<LinkButton onClick={()=>onDrill('all')}>Call logs</LinkButton>} className="dashboard-activity">
        <div className="dashboard-activity-main"><div className="dashboard-ring" style={{'--progress':total?Math.round(done/total*100):0}}><div><strong>{val(total)}</strong><small>Total calls</small></div></div><div className="dashboard-activity-legend">
        {[[CheckCircle2,'Completed',done,'Completed'],[Clock,'Callbacks pending',callbacks,'Callback Scheduled'],[PhoneCall,'Unanswered',unanswered,'Unanswered'],[ShieldAlert,'Needs attention',attention,'Needs Attention']].map(([Icon,label,count,status])=><button key={label} onClick={()=>onDrill(status)}><Icon size={16}/><span>{label}</span><b>{val(count)}</b></button>)}</div></div>
      </Card>
      <Card title="Needs your attention" className="dashboard-attention">
        {[[Clock,'Callbacks pending',callbacks,'Callback Scheduled'],[ShieldAlert,'Needs attention',attention,'Needs Attention'],[RefreshCw,'Unanswered / retrying',unanswered,'Unanswered']].map(([Icon,label,count,status])=><button className="dashboard-action-row" key={label} onClick={()=>onDrill(status)}><Icon size={18}/><span>{label}</span><strong>{val(count)}</strong><ArrowRight size={14}/></button>)}
      </Card>
      <Card title="Calls this week" action={<span className="dashboard-muted">Last 7 days</span>} className="dashboard-week">
        <div className="dashboard-chart" role="img" aria-label={days.map(d=>displayDay(d.key)+': '+d.total+' calls, '+d.completed+' completed').join('; ')}>
          {days.map(d=><div className="dashboard-bar-column" key={d.key} title={d.total+' calls • '+d.completed+' completed'}><div className="dashboard-bar-track"><div className="dashboard-bar" style={{height:(d.total/max*100)+'%'}}><div style={{height:(d.total? d.completed/d.total*100:0)+'%'}}/></div></div><small>{displayDay(d.key)}</small></div>)}
        </div><div className="dashboard-chart-key"><span><i/> Total calls</span><span><i/> Completed</span></div>
      </Card>
      <Card title="Retry queue" className="dashboard-retry" action={<LinkButton onClick={()=>onDrill('Unanswered')}>View queue</LinkButton>}><div className="dashboard-number">{val(unanswered)}</div><p className="dashboard-muted">Unanswered calls in the selected period</p><button className="dashboard-control" onClick={()=>onNavigate('schedule')}><Calendar size={16}/> Call schedule</button></Card>
      <Card title="Sarvam credit" className="dashboard-credit"><p className="dashboard-muted">Check available credit in Sarvam billing. Call usage is available in Cost Analytics.</p><LinkButton onClick={()=>onNavigate('cost')}>View cost analytics</LinkButton></Card>
      <Card title="Recent calls" className="dashboard-recent" action={<LinkButton onClick={()=>onDrill('all')}>View all</LinkButton>}>
        {!rows.length ? <p className="dashboard-muted">{connected?'No calls in this period.':'Waiting for call data…'}</p> : rows.map((c,i)=><button className="dashboard-recent-row" key={c.call_id || i} onClick={()=>onSelectCall(c)}><span><strong>{c.farmer_name || 'Farmer'}</strong><small>{c.call_id || ''}</small></span><span className="dashboard-status">{c.status || c.call_state_name || 'Unknown'}</span><ArrowRight size={14}/></button>)}
      </Card>
    </div>
  </>;
}

export function CallSchedule({ calls, onSelectCall }) {
  const [date, setDate] = useState(dateKey());
  const events = calls.filter(c => pending(c) && isCallOnDate(c.scheduled_callback_time,date)).sort((a,b)=>String(a.scheduled_callback_time).localeCompare(String(b.scheduled_callback_time)));
  return <Card title="Scheduled callbacks" action={<input type="date" aria-label="Schedule date" value={date} onChange={e=>setDate(e.target.value || dateKey())}/>}>
    <p className="dashboard-muted">Callbacks recorded by the call system for this date.</p>
    {events.length ? events.map((c,i)=><button key={c.call_id || i} className="dashboard-recent-row" onClick={()=>onSelectCall(c)}><span><strong>{c.farmer_name || 'Farmer'}</strong><small>{c.scheduled_callback_time}</small></span><span className="dashboard-status">{c.status || 'Pending'}</span><ArrowRight size={14}/></button>) : <p className="dashboard-empty">No scheduled callbacks for this date.</p>}
  </Card>;
}
