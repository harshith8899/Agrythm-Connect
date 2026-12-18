import React from 'react';
import { PhoneCall, Users, IndianRupee, Settings } from 'lucide-react';

const TABS = [
  { id: 'overview', label: 'Calls', icon: PhoneCall },
  { id: 'farmers', label: 'Farmers', icon: Users },
  { id: 'cost', label: 'Cost', icon: IndianRupee },
  { id: 'settings', label: 'Settings', icon: Settings },
];

/** Floating mobile bottom dock with active highlight pill. */
export const MobileNav = ({ activeTab, setActiveTab }) => (
  <nav
    className="lg:hidden fixed bottom-2.5 inset-x-2.5 mx-auto max-w-md z-40 rounded-2xl bg-white/90 dark:bg-slate-900/90 backdrop-blur-xl border border-slate-200/80 dark:border-slate-800 shadow-xl grid grid-cols-4 px-1 py-1"
    style={{ marginBottom: 'env(safe-area-inset-bottom)' }}
    aria-label="Main navigation"
  >
    {TABS.map(({ id, label, icon: Icon }) => {
      const active = activeTab === id;
      return (
        <button
          key={id}
          type="button"
          onClick={() => setActiveTab(id)}
          aria-current={active ? 'page' : undefined}
          className={`flex flex-col items-center justify-center gap-0.5 py-1 text-[11px] font-semibold cursor-pointer transition-colors ${
            active ? 'text-trust-navy dark:text-teal-400' : 'text-slate-400 dark:text-slate-500'
          }`}
        >
          <span className={`px-3.5 py-1 rounded-xl transition-colors ${active ? 'bg-trust-navy/10 dark:bg-teal-500/20' : ''}`}>
            <Icon className={`w-[18px] h-[18px] ${active ? 'text-trust-navy dark:text-teal-400' : 'text-slate-400 dark:text-slate-500'}`} />
          </span>
          <span>{label}</span>
        </button>
      );
    })}
  </nav>
);
