// Trust AI Light System Design Tokens & Constants
export const TRUST_AI_THEME = {
  colors: {
    navy: '#0F2444',
    green: '#1E6F43',
    canvas: '#F8FAFC',
    card: '#FFFFFF',
    textPrimary: '#0F172A',
    textSecondary: '#64748B',
    border: 'rgba(226, 232, 240, 0.8)',
  },
  typography: {
    subHeader: 'text-[11px] font-bold tracking-wider text-slate-500 uppercase',
  },
  card: 'bg-white rounded-2xl border border-slate-200/80 p-5 transition-all duration-200',
};

// Backend API. In development the address is empty and Vite proxies /api to the Python backend (see vite.config.js).
// For a hosted dashboard set VITE_API_URL (for example https://api.example.com) when building.
export const API_BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '');

// The Mock Trust AI page (public/mock-trust-ai.html): same tab, so it shares this sign-in.
export const MOCK_TRUST_AI_URL = '/mock-trust-ai.html';

export const API_CONFIG = {
  farmersApiUrl: `${API_BASE}/api/farmers`,
  callLogsApiUrl: `${API_BASE}/api/calls?with_deleted=1`,   // deleted logs come without details, for the cost page only
};

export const CALL_STATE_LIST = [
  { id: 'S01', label: 'Scheduled', tone: 'slate' },
  { id: 'S02', label: 'Calling', tone: 'blue' },
  { id: 'S03', label: 'Connected', tone: 'cyan' },
  { id: 'S04', label: 'Completed', tone: 'emerald' },
  { id: 'S05', label: 'No Answer', tone: 'amber' },
  { id: 'S06', label: 'Retry Scheduled', tone: 'orange' },
  { id: 'S07', label: 'Network Interrupted', tone: 'rose' },
  { id: 'S08', label: 'Processing Failed', tone: 'red' },
  { id: 'S09', label: 'Fallback Sent', tone: 'indigo' },
  { id: 'S10', label: 'Clarification Required', tone: 'amber' },
  { id: 'S11', label: 'Human Escalation', tone: 'rose' },
  { id: 'S12', label: 'Awaiting Human', tone: 'purple' },
  { id: 'S13', label: 'Resolved', tone: 'teal' },
  { id: 'S14', label: 'Closed', tone: 'slate' },
];

export const CALL_STATES_BY_ID = Object.fromEntries(CALL_STATE_LIST.map((item) => [item.id, item]));

export const getCallStateBadgeClass = (stateId) => {
  switch (String(stateId || '').toUpperCase()) {
    case 'S02':
      return 'bg-blue-50 text-blue-700 border-blue-200';
    case 'S03':
      return 'bg-cyan-50 text-cyan-700 border-cyan-200';
    case 'S04':
      return 'bg-emerald-50 text-emerald-700 border-emerald-200';
    case 'S05':
    case 'S10':
      return 'bg-amber-50 text-amber-800 border-amber-200';
    case 'S06':
      return 'bg-orange-50 text-orange-700 border-orange-200';
    case 'S07':
    case 'S08':
    case 'S11':
      return 'bg-rose-50 text-rose-700 border-rose-200';
    case 'S09':
      return 'bg-indigo-50 text-indigo-700 border-indigo-200';
    case 'S12':
      return 'bg-purple-50 text-purple-700 border-purple-200';
    case 'S13':
      return 'bg-teal-50 text-teal-700 border-teal-200';
    case 'S14':
      return 'bg-slate-100 text-slate-700 border-slate-300';
    case 'S01':
    default:
      return 'bg-slate-50 text-slate-600 border-slate-200';
  }
};

export const getOutcomeBadgeClass = (outcome) => {
  switch (String(outcome || '').trim()) {
    case 'Completed':
      return 'bg-emerald-50 text-emerald-700 border-emerald-200';
    case 'Follow-up Required':
      return 'bg-amber-50 text-amber-800 border-amber-200';
    case 'Human Escalation':
      return 'bg-rose-50 text-rose-700 border-rose-200';
    case 'Unresolved':
      return 'bg-slate-100 text-slate-700 border-slate-300';
    default:
      return 'bg-slate-50 text-slate-500 border-slate-200';
  }
};
