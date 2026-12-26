import React, { useEffect, useState } from 'react';
import { Menu, Home, PhoneCall, Calendar, Users, MessageCircleQuestionMark, IndianRupee, ShieldCheck, Settings, Sprout, User, LogOut, Bell, Smartphone, Monitor, X } from 'lucide-react';
import { MOCK_TRUST_AI_URL } from '../utils/constants';

export const PRIMARY_NAV = [
  ['overview', 'Overview', Home],
  ['calls', 'Call Logs', PhoneCall],
  ['schedule', 'Call Schedule', Calendar],
  ['farmers', 'Farmers', Users],
  ['consultation', 'Consultation', MessageCircleQuestionMark],
  ['cost', 'Cost Analytics', IndianRupee],
];
const UTILITY_NAV = [
  ['system', 'System Status', ShieldCheck],
  ['settings', 'Settings', Settings],
  ['mock-trust-ai', 'Mock Trust AI', Sprout, MOCK_TRUST_AI_URL],
];
export const PAGE_TITLES = Object.fromEntries([...PRIMARY_NAV, ...UTILITY_NAV].map(([id, label]) => [id, label]));
const MOBILE_TABS = [['overview', 'Home', Home], ['calls', 'Calls', PhoneCall], ['farmers', 'Farmers', Users], ['schedule', 'Schedule', Calendar]];

export const APPEARANCE_PALETTES = [
  ['leaf','Light green','#b9dfc2'], ['gray','Light gray','#d3dadd'],
  ['blue','Soft blue','#c4d9ec'], ['violet','Soft lavender','#d9cce9'], ['ember','Soft sand','#ecd9c3'],
];
const APPEARANCE_KEY = 'agrythm.dashboard.appearance';
export function useDashboardAppearance() {
  const read = () => {
    try {
      const p = JSON.parse(localStorage.getItem(APPEARANCE_KEY) || '{}');
      return { theme: p.theme === 'dark' ? 'dark' : 'light', palette: APPEARANCE_PALETTES.some(([id]) => id === p.palette) ? p.palette : 'leaf' };
    } catch { return { theme: 'light', palette: 'leaf' }; }
  };
  const [appearance, setAppearance] = useState(read);
  useEffect(() => {
    try { localStorage.setItem(APPEARANCE_KEY, JSON.stringify(appearance)); } catch {}
  }, [appearance]);
  useEffect(() => {
    const onStorage = event => { if (event.key === APPEARANCE_KEY) setAppearance(read()); };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);
  return [appearance, setAppearance];
}

function NavButton({ item, activeTab, navigate, className = '' }) {
  const [id, label, Icon, href] = item;
  return <button type="button" className={`dashboard-nav-button ${className}`} title={label} aria-label={label} aria-current={activeTab === id ? 'page' : undefined}
    onClick={() => href ? window.open(href, '_blank', 'noopener') : navigate(id)}>
    <Icon size={19} aria-hidden="true" /><span>{label}</span>
  </button>;
}

export function DashboardShell({ activeTab, navigate, children, onLogout, appearance, metrics, onPending, isConnected, lastSynced, embeddedPreview = false }) {
  const [expanded, setExpanded] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [menu, setMenu] = useState(null);
  const [preview, setPreview] = useState(false);
  const [previewTab, setPreviewTab] = useState(activeTab);
  const [phone, setPhone] = useState(() => window.matchMedia('(max-width: 760px)').matches);
  useEffect(() => {
    const m = window.matchMedia('(max-width: 760px)');
    const update = () => { setPhone(m.matches); setDrawer(false); setMenu(null); };
    m.addEventListener('change', update);
    return () => m.removeEventListener('change', update);
  }, []);
  const go = tab => { navigate(tab); setDrawer(false); setMenu(null); window.scrollTo(0, 0); };
  const pending = (metrics?.callbacksCallsCount || 0) + (metrics?.needsAttentionCallsCount || 0);
  const toggleNav = () => { setMenu(null); if (phone) setDrawer(v => !v); else setExpanded(v => !v); };
  const startPreview = () => { setMenu(null); setPreviewTab(activeTab); setPreview(true); };
  const previewUrl = new URL(window.location.pathname, window.location.origin);
  previewUrl.searchParams.set('dashboardPreview', 'mobile');
  previewUrl.searchParams.set('tab', previewTab);
  const account = <button type="button" className="dashboard-nav-button dashboard-account" title="Operations profile" aria-label="Operations profile" aria-expanded={menu === 'account'} onClick={() => setMenu(v => v === 'account' ? null : 'account')}><User size={19} /><span>Operations</span></button>;
  useEffect(() => {
    const onKey = e => { if (e.key === 'Escape') { setDrawer(false); setMenu(null); setPreview(false); } };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  return <div className={`dashboard-app ${expanded ? 'sidebar-expanded' : 'sidebar-compact'}`} data-palette={appearance.palette} data-theme={appearance.theme}>
    {preview && !embeddedPreview ? <section className="dashboard-preview" aria-label="Mobile dashboard preview">
      <div className="dashboard-preview-bar"><div><strong>Mobile view</strong><small>414px phone preview</small></div><button className="dashboard-control" onClick={() => setPreview(false)}><Monitor size={17}/> Desktop view</button></div>
      <iframe className="dashboard-preview-frame" title="Agrythm Connect mobile dashboard" src={previewUrl.toString()} />
    </section> : <div className="dashboard-shell">
      <header className="dashboard-topbar">
        <div className="dashboard-brand-group">
          <button className="dashboard-menu-toggle" type="button" aria-label={(phone ? drawer : expanded) ? 'Collapse sidebar' : 'Expand sidebar'} aria-expanded={phone ? drawer : expanded} aria-controls="dashboard-sidebar" onClick={toggleNav}><Menu size={24}/></button>
          <button className="dashboard-wordmark" onClick={() => go('overview')} aria-label="Agrythm Connect home"><img src="/agrythm-logo.png" alt="" /><span>Agrythm Connect</span></button>
        </div>
        <nav className="dashboard-primary-nav" aria-label="Primary navigation">{PRIMARY_NAV.map(item => <NavButton key={item[0]} item={item} activeTab={activeTab} navigate={go}/>)}</nav>
        <div className="dashboard-header-actions">
          {!embeddedPreview && <button type="button" className="dashboard-control dashboard-device-toggle" title="Preview mobile dashboard" aria-label="Mobile view" onClick={startPreview}><Smartphone size={18}/><span>Mobile view</span></button>}
          <button type="button" className="dashboard-control dashboard-bell" aria-label={`Notifications, ${pending} pending actions`} aria-expanded={menu === 'notes'} onClick={() => setMenu(v => v === 'notes' ? null : 'notes')}><Bell size={20}/>{pending > 0 && <b>{pending}</b>}</button>
        </div>
      </header>
      {drawer && <button className="dashboard-shade" type="button" aria-label="Close navigation" onClick={() => {setDrawer(false);setMenu(null);}}/>}
      <aside id="dashboard-sidebar" className={`dashboard-rail ${drawer ? 'drawer-open' : ''}`} aria-label="Utility navigation">
        <div className="dashboard-mobile-menu">{PRIMARY_NAV.map(item => <NavButton key={item[0]} item={item} activeTab={activeTab} navigate={go}/>)}</div>
        <nav className="dashboard-utility-nav" aria-label="System settings">{UTILITY_NAV.map(item => <NavButton key={item[0]} item={item} activeTab={activeTab} navigate={go}/>)}</nav>
        <div className="dashboard-rail-spacer"/>{account}
      </aside>
      <main className="dashboard-main" data-page={activeTab}>
        <div className="dashboard-page-heading"><h1>{PAGE_TITLES[activeTab] || 'Overview'}</h1><span className="dashboard-sync">{isConnected ? 'Live sync' : 'Connecting'}{lastSynced ? ` · ${lastSynced.toLocaleTimeString('en-IN',{hour:'2-digit',minute:'2-digit'})}` : ''}</span></div>
        {children}
      </main>
      <nav className="dashboard-mobile-nav" aria-label="Mobile navigation">{MOBILE_TABS.map(item => <NavButton key={item[0]} item={item} activeTab={activeTab} navigate={go}/>)}</nav>
      {menu === 'account' && <div className="dashboard-pop dashboard-account-menu" role="dialog" aria-label="Operations profile"><div className="dashboard-pop-heading"><strong>Operations workspace</strong><button title="Close" aria-label="Close profile" onClick={() => setMenu(null)}><X size={17}/></button></div><button className="dashboard-menu-item" onClick={() => go('settings')}><Settings size={17}/> Settings</button><button className="dashboard-menu-item" onClick={() => {setMenu(null);onLogout();}}><LogOut size={17}/> Sign out</button></div>}
      {menu === 'notes' && <div className="dashboard-pop dashboard-notifications" role="dialog" aria-label="Notifications"><div className="dashboard-pop-heading"><strong>Needs your attention</strong><button title="Close" aria-label="Close notifications" onClick={() => setMenu(null)}><X size={17}/></button></div>
        <button className="dashboard-menu-item" onClick={() => {setMenu(null);onPending('Callback Scheduled');}}><b>{metrics?.callbacksCallsCount || 0}</b> Callbacks pending</button>
        <button className="dashboard-menu-item" onClick={() => {setMenu(null);onPending('Needs Attention');}}><b>{metrics?.needsAttentionCallsCount || 0}</b> Needs attention</button>
      </div>}
    </div>}
  </div>;
}
