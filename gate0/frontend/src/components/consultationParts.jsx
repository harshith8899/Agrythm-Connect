import React from 'react';

// Small pieces the Consultation page and its call drawer share
export const LANGUAGES = { hi: 'Hindi', kn: 'Kannada', te: 'Telugu', en: 'English' };

export const RESULT = {
  answered: { text: 'Answered', tone: 'emerald' },
  agronomist: { text: 'Sent to agronomist', tone: 'amber' },
  failed: { text: 'No answer, sent to agronomist', tone: 'rose' },
  limit: { text: 'Month used up', tone: 'blue' },
  no_plan: { text: 'No plan', tone: 'slate' },
  working: { text: 'In progress', tone: 'slate' },
};
export const REVIEW = {
  to_review: { text: 'Waiting for agronomist', tone: 'amber' },
  reviewed: { text: 'Done', tone: 'emerald' },
};

const TONE = {
  emerald: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  amber: 'bg-amber-50 text-amber-800 border-amber-200',
  rose: 'bg-rose-50 text-rose-700 border-rose-200',
  blue: 'bg-blue-50 text-blue-700 border-blue-200',
  slate: 'bg-slate-100 text-slate-600 border-slate-200',
};
export const Pill = ({ text, tone }) => (
  <span className={`inline-flex items-center px-2 py-0.5 rounded-full border text-[11px] font-semibold whitespace-nowrap ${TONE[tone]}`}>{text}</span>
);

export const callTime = (t) => (t ? new Date(t).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', hour12: true, timeZone: 'Asia/Kolkata' }) : '');
export const rupees = (n) => (n === null || n === undefined ? 'Not known' : n > 0 && n < 0.01 ? 'Under ₹0.01' : `₹${Number(n).toFixed(2)}`);
