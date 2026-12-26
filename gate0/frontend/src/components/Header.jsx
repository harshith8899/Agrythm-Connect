import React from 'react';
import { RefreshCw, Send, Clock } from 'lucide-react';
import CancelQueueButton from './CancelQueueButton';

export const Header = ({ isBackendOnline=true, onTriggerDemo, triggeringDemo, autoDispatcher, onToggleAutoDispatcher }) => {
  const enabled=Boolean(autoDispatcher?.enabled);
  const live=Boolean(autoDispatcher?.live);
  const dailyTime=(autoDispatcher?.scheduledTime || '09:00 AM').replace(' IST','');
  return <section className="dashboard-weather">
    <div className="dashboard-weather-label"><strong>Weather calls</strong><button className="dashboard-dispatcher" type="button" disabled={!isBackendOnline} onClick={onToggleAutoDispatcher} title={'Toggle automatic daily dispatcher ('+dailyTime+' IST)'}><Clock size={15}/><i data-enabled={enabled}/><span>Auto Dispatcher {enabled?'Active':'Paused'}</span></button></div>
    <div className="dashboard-weather-actions"><button type="button" className="dashboard-control dashboard-accent-button" disabled={triggeringDemo || !isBackendOnline} onClick={onTriggerDemo} title={live?'Send today’s calls now (real calls)':'Send today’s simulated calls now'}>{triggeringDemo?<RefreshCw size={15} className="animate-spin"/>:<Send size={15}/>} {triggeringDemo?'Sending…':'Send now'}{!live && <span className="dashboard-simulation"> · simulated</span>}</button><CancelQueueButton disabled={!isBackendOnline}/></div>
  </section>;
};
