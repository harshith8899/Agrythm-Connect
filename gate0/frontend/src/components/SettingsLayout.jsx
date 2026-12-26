import React, { useEffect, useRef, useState } from 'react';
import { Search } from 'lucide-react';
import { APPEARANCE_PALETTES } from './DashboardShell';

const SECTION_NAMES = ['Appearance','Escalations','Calls','Calls and messages','Messages to farmers','Recent changes'];
const searchable = el => [el.textContent, ...Array.from(el.querySelectorAll('input, select, textarea, button, label, option')).map(c=>[c.value,c.getAttribute('aria-label'),c.getAttribute('title'),c.getAttribute('placeholder'),c.getAttribute('aria-checked')].filter(Boolean).join(' '))].join(' ').toLowerCase();
export function SettingsLayout({ appearance, setAppearance, children }) {
  const [query,setQuery] = useState('');
  const [section,setSection] = useState('Appearance');
  const [matches,setMatches] = useState(0);
  const ref=useRef(null);
  useEffect(()=>{
    const root=ref.current;
    if(!root)return;
    const tokens=query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const match = value => tokens.every(t=>value.includes(t));
    const apply=()=>{
      let count=0;
      root.querySelectorAll('[data-settings-section]').forEach(card=>{
        const name=card.dataset.settingsSection;
        const rows=Array.from(card.querySelector('[data-settings-rows]')?.children || []);
        const headingMatch=tokens.length>0 && match(name.toLowerCase());
        let found=0;
        rows.forEach(row=>{const visible=!tokens.length || headingMatch || match(searchable(row));row.hidden=!visible;if(visible)found++;});
        const visible=tokens.length?(headingMatch || found>0 || match(searchable(card))):name===section;
        card.hidden=!visible;
        if(visible)count++;
      });
      setMatches(count);
    };
    apply();
    const observer=new MutationObserver(apply);
    observer.observe(root,{childList:true,characterData:true,subtree:true});
    root.addEventListener('input',apply);root.addEventListener('change',apply);
    return ()=>{observer.disconnect();root.removeEventListener('input',apply);root.removeEventListener('change',apply);};
  },[query,section,appearance]);
  return <div className="dashboard-settings">
    <div className="dashboard-settings-nav"><label className="dashboard-search"><Search size={17}/><input aria-label="Search all settings" placeholder="Search settings" value={query} onChange={e=>setQuery(e.target.value)}/></label>
      <nav aria-label="Settings sections">{SECTION_NAMES.map(name=><button key={name} aria-current={!query && section===name?'page':undefined} onClick={()=>{setSection(name);setQuery('');}}>{name}</button>)}</nav>
    </div>
    <div ref={ref} className="dashboard-settings-content">
      <section className="dashboard-card" data-settings-section="Appearance">
        <div className="dashboard-card-heading"><h2>Appearance</h2></div>
        <div data-settings-rows>
          <div className="dashboard-settings-row"><div><strong>Theme</strong><p>Choose light or dark display.</p></div><div className="dashboard-segments">{['light','dark'].map(theme=><button key={theme} aria-pressed={appearance.theme===theme} onClick={()=>setAppearance(p=>({...p,theme}))}>{theme==='light'?'Light':'Dark'}</button>)}</div></div>
          <div className="dashboard-settings-row"><div><strong>Dashboard palette</strong><p>Applies across all pages, charts and controls.</p></div><div className="dashboard-palette-options">{APPEARANCE_PALETTES.map(([palette,name,color])=><button key={palette} aria-pressed={appearance.palette===palette} onClick={()=>setAppearance(p=>({...p,palette}))}><i style={{backgroundColor:color}}/>{name}</button>)}</div></div>
        </div>
      </section>
      {children}
      {query.trim() && matches===0 && <p className="dashboard-empty">No settings match your search.</p>}
    </div>
  </div>;
}
