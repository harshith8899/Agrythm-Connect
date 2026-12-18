import React from 'react';
import {
  PhoneCall,
  Users,
  IndianRupee,
  ShieldCheck,
  Settings,
  Sprout,
} from 'lucide-react';
import { MOCK_TRUST_AI_URL } from '../utils/constants';

const DOCK_ITEMS = [
  { id: 'overview', label: 'Calls', icon: PhoneCall },
  { id: 'farmers', label: 'Farmers', icon: Users },
  { id: 'cost', label: 'Cost & Analytics', icon: IndianRupee },
  { id: 'system', label: 'System', icon: ShieldCheck },
  { id: 'settings', label: 'Settings', icon: Settings },
  { id: 'mock-trust-ai', label: 'Trust AI', icon: Sprout, href: MOCK_TRUST_AI_URL },
];

/** Desktop floating pill dock for navigation in light mode. */
export const FloatingDock = ({ activeTab, setActiveTab }) => (
  <nav
    aria-label="Floating dock navigation"
    className="hidden lg:flex fixed bottom-4 left-1/2 -translate-x-1/2 z-40 items-center gap-1 p-1.5 rounded-2xl bg-white/95 backdrop-blur-xl border border-slate-200/80 shadow-xl"
  >
    {DOCK_ITEMS.map(({ id, label, icon: Icon, href }) => {
      const active = activeTab === id;
      return (
        <button
          key={id}
          type="button"
          onClick={() => {
            if (href) {
              window.location.assign(href);
              return;
            }
            setActiveTab(id);
          }}
          aria-current={active ? 'page' : undefined}
          className={`h-9 px-3 rounded-xl inline-flex items-center gap-1.5 text-xs font-semibold transition-all cursor-pointer ${
            active
              ? 'bg-trust-navy text-white shadow-xs'
              : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
          }`}
        >
          <Icon className="w-4 h-4 shrink-0" />
          <span>{label}</span>
        </button>
      );
    })}
  </nav>
);
