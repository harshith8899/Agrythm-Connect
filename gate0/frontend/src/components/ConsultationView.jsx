import React, { useCallback, useEffect, useState } from 'react';
import { Search } from 'lucide-react';
import { confirmDialog, getConsultations, removeConsultationPlan, setConsultationPlan, updateFarmer } from '../utils';
import { ConsultationDrawer } from './ConsultationDrawer';
import { Pill, RESULT, REVIEW, callTime, rupees } from './consultationParts';

// Farmer consultation (user, 19 Dec 2026): who has a plan, what farmers asked on calls, and the agronomist's answers
const SHOWN = 25;
const FILTERS = [
  ['', 'All calls', () => true],
  ['review', 'Waiting for agronomist', (c) => c.review === 'to_review'],
  ['answered', 'Answered', (c) => c.status === 'answered'],
  ['no_plan', 'Asked without a plan', (c) => c.status === 'no_plan'],
  ['limit', 'Month used up', (c) => c.status === 'limit'],
];
// the phone line treats these farmers as an unknown number, plan or not (19 Dec 2026)
const BLOCKED = {
  no_phone: 'No phone number: this farmer cannot ask on a call. Add it in Farmer Directory.',
  inactive: 'Inactive: when this farmer calls, they hear that the number is not registered.',
  no_consent: 'No call consent: when this farmer calls, they hear that the number is not registered. Add consent in Farmer Directory.',
  stopped: 'This farmer asked us to stop the calls, so questions are not answered either.',
};
const dayOf = (d) => (d ? new Date(`${d}T00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) : '');

const Tile = ({ value, text }) => (
  <div className="bg-white rounded-2xl border border-slate-200/80 p-4">
    <p className="text-2xl font-bold text-slate-900 leading-tight">{value}</p>
    <p className="text-xs text-slate-500 mt-0.5">{text}</p>
  </div>
);

const PlanRow = ({ farmer: f, plans, onSave, onActivate, busy }) => {
  const [plan, setPlan] = useState(f.plan_id);
  const canActivate = f.blocked === 'inactive' && f.own;       // everything else has to be put right first
  const noUse = Boolean(f.blocked) && !canActivate;
  const name = f.name || 'No name';
  return (
    <li className="py-3 grid gap-3 items-center md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_19.5rem]">
      <div className="min-w-0">
        <p className="text-sm font-semibold text-slate-900 truncate">{name}</p>
        <p className="text-xs text-slate-500 truncate">{[f.village, f.crop].filter(Boolean).join(', ')}{f.farmer_ids.length > 1 ? `, ${f.farmer_ids.length} records` : ''}</p>
        {f.blocked && <p className="text-xs text-rose-700 mt-0.5">{BLOCKED[f.blocked]}{f.blocked === 'inactive' && !f.own ? ' Make them active in Trust AI.' : ''}</p>}
      </div>
      {f.plan ? (
        <div className="text-xs text-slate-600 space-y-1">
          <p><Pill text={f.plan} tone="emerald" /> <span className="ml-1">{f.used} of {f.limit} used until {dayOf(f.until)}</span></p>
          <div className="h-1.5 rounded-full bg-slate-100 overflow-hidden" aria-hidden="true">
            <div className={`h-full rounded-full ${f.left ? 'bg-trust-green' : 'bg-rose-600'}`} style={{ width: `${Math.min(100, (100 * f.used) / f.limit)}%` }} />
          </div>
        </div>
      ) : <p><Pill text="No plan" tone="slate" /></p>}
      <div className="flex flex-wrap gap-2 md:justify-end">
          <select value={plan} onChange={(e) => setPlan(e.target.value)} disabled={busy || noUse} aria-label={`Plan for ${name}`} className="h-9 px-2 flex-1 w-0 min-w-28 md:flex-none bg-slate-50 border border-slate-200 rounded-xl text-xs font-semibold text-slate-700 cursor-pointer">
            {!f.plan_id && <option value="">Choose a plan</option>}
            {plans.map((p) => <option key={p.plan_id} value={p.plan_id}>{p.name}, ₹{p.price_inr}</option>)}
          </select>
          <button type="button" disabled={busy || noUse || !plan || plan === f.plan_id} onClick={() => onSave(f, plan)} className="h-9 px-3 rounded-xl bg-trust-navy text-white text-xs font-semibold hover:bg-slate-800 disabled:opacity-40 cursor-pointer">{f.plan ? 'Change plan' : 'Give plan'}</button>
          {f.plan && canActivate && <button type="button" disabled={busy} onClick={() => onActivate(f)} className="h-9 px-3 rounded-xl bg-trust-green text-white text-xs font-semibold hover:bg-emerald-600 disabled:opacity-50 cursor-pointer">Make active</button>}
          {f.plan && <button type="button" disabled={busy} onClick={() => onSave(f, '')} className="h-9 px-3 rounded-xl bg-white border border-rose-200 text-rose-700 text-xs font-semibold hover:bg-rose-50 disabled:opacity-50 cursor-pointer">Remove</button>}
      </div>
    </li>
  );
};

const Plans = ({ plans, farmers, onChanged, onFarmersChanged }) => {
  const [search, setSearch] = useState('');
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState(null);
  const q = search.trim().toLowerCase();
  const found = farmers.filter((f) => !q || [f.name, f.village, f.crop, ...f.farmer_ids].join(' ').toLowerCase().includes(q));
  const save = async (f, plan) => {
    if (!plan && !(await confirmDialog({
      title: `Remove the plan of ${f.name}?`, message: 'On the next call this farmer hears about the plans instead of an answer. What was asked before stays here.',
      confirmLabel: 'Remove plan', cancelLabel: 'Keep', tone: 'danger',
    }))) return;
    const activate = Boolean(plan) && f.blocked === 'inactive';
    if (activate && !(await confirmDialog({
      title: `${f.name} is inactive`, message: `A plan is of no use while this farmer is inactive: on a call they hear that the number is not registered. Make ${f.name} active and give the plan? An active farmer also gets the daily weather call when that is on.`,
      confirmLabel: 'Make active and give plan', cancelLabel: 'Cancel',
    }))) return;
    setBusy(true);
    try {
      const out = plan ? await setConsultationPlan(f.farmer_id, plan, activate) : await removeConsultationPlan(f.farmer_id);
      await onChanged();
      if (activate && onFarmersChanged) onFarmersChanged();      // Farmer Directory shows it too
      setNote({ ok: true, text: plan ? `${f.name} ${activate ? 'is active and' : 'now'} has the ${out.plan} plan: ${out.left} of ${out.limit} consultations left this month.` : `${f.name} has no plan now.` });
    } catch (err) {
      setNote({ ok: false, text: err.message });
    } finally {
      setBusy(false);
    }
  };
  const makeActive = async (f) => {
    setBusy(true);
    try {
      await updateFarmer(f.farmer_id, { active: true });
      await onChanged();
      if (onFarmersChanged) onFarmersChanged();
      setNote({ ok: true, text: `${f.name} is active. The ${f.plan} plan can be used on the next call.` });
    } catch (err) {
      setNote({ ok: false, text: err.message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="bg-white rounded-2xl border border-slate-200/80 p-4 sm:p-5" aria-labelledby="plans-title">
      <h2 id="plans-title" className="text-base font-bold text-slate-900">Farmers and plans</h2>
      <p className="text-sm text-slate-500 mt-0.5">{plans.map((p) => `${p.name}: ₹${p.price_inr} for ${p.consultations} a month`).join(', ')}</p>
      <label className="relative block mt-3 max-w-sm">
        <Search className="w-4 h-4 text-slate-400 absolute left-3 top-3" aria-hidden="true" />
        <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Name, village or crop" aria-label="Find a farmer" className="h-10 pl-9 pr-3 w-full bg-slate-50 border border-slate-200 rounded-xl text-sm focus:outline-hidden focus:bg-white focus:border-trust-navy" />
      </label>
      {note && <p role="status" className={`mt-2 text-sm font-semibold ${note.ok ? 'text-trust-green' : 'text-rose-700'}`}>{note.text}</p>}
      {found.length === 0 ? <p className="mt-4 text-sm text-slate-500">{q ? 'No farmer matches this search.' : 'No farmers yet. Add one in Farmer Directory.'}</p> : (
        <ul className="mt-2 divide-y divide-slate-100">
          {found.slice(0, SHOWN).map((f) => <PlanRow key={`${f.farmer_id}:${f.plan_id}`} farmer={f} plans={plans} onSave={save} onActivate={makeActive} busy={busy} />)}
        </ul>
      )}
      {found.length > SHOWN && <p className="mt-2 text-xs text-slate-500">Showing {SHOWN} of {found.length} farmers. Search to find the others.</p>}
    </section>
  );
};

const Calls = ({ calls, onOpen }) => {
  const [filter, setFilter] = useState('');
  const rows = calls.filter(FILTERS.find(([k]) => k === filter)[2]);
  return (
    <section className="bg-white rounded-2xl border border-slate-200/80 p-4 sm:p-5" aria-labelledby="calls-title">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="calls-title" className="text-base font-bold text-slate-900">Questions asked on calls</h2>
        <select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Show" className="h-10 px-3 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-700 cursor-pointer">
          {FILTERS.map(([k, text, f]) => <option key={k} value={k}>{text} ({calls.filter(f).length})</option>)}
        </select>
      </div>
      {rows.length === 0 ? <p className="mt-4 text-sm text-slate-500">{calls.length ? 'No calls of this kind.' : 'No questions yet. A question shows here as soon as a farmer asks one on a call.'}</p> : (
        <ul className="mt-2 divide-y divide-slate-100">
          {rows.map((c) => (
            <li key={c.consultation_id}>
              <button type="button" onClick={() => onOpen(c.consultation_id)} className="w-full text-left py-3 px-2 -mx-2 rounded-xl hover:bg-slate-50 cursor-pointer grid gap-x-4 gap-y-1 items-center md:grid-cols-[7.5rem_minmax(0,1fr)_minmax(0,2fr)_10.5rem_4rem]">
                <span className="text-xs text-slate-500">{callTime(c.created_at)}</span>
                <span className="text-sm font-semibold text-slate-900 truncate">{c.farmer_name || 'No name'}</span>
                <span className="text-sm text-slate-700 min-w-0"><span className="block line-clamp-2">{c.question}</span>{c.questions > 1 && <span className="text-xs text-slate-500">and {c.questions - 1} more</span>}</span>
                <span className="flex flex-wrap gap-1.5"><Pill {...(c.review ? REVIEW[c.review] : RESULT[c.status] || RESULT.working)} />{c.simulated && <Pill text="Simulated" tone="slate" />}</span>
                <span className="text-xs text-slate-500 md:text-right">{rupees(c.cost.total_inr)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
};

const missing = (ready) => [
  !ready.gemini && 'the Gemini key is not set, so every question goes to the agronomist',
  !ready.agent && 'the Sarvam agent is not connected to consultation yet, so farmers cannot ask on a call',
  !ready.calls && 'calls are set to Simulated',
].filter(Boolean);

export const ConsultationView = ({ onFarmersChanged }) => {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [open, setOpen] = useState('');
  const load = useCallback(async () => {
    try {
      setData(await getConsultations());
      setError('');
    } catch (err) {
      setError(err.message);
    }
  }, []);
  useEffect(() => {
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, 20000);       // a call that just happened shows by itself
    return () => clearInterval(timer);
  }, [load]);
  if (!data) return <p className="text-sm text-slate-600">{error ? `Consultation could not be loaded: ${error}` : 'Loading…'}</p>;
  const { overview: o, calls, plans, farmers } = data;
  const notes = missing(o.ready);
  return (
    <div className="space-y-4">
      {error && <p role="alert" className="text-sm font-semibold text-rose-700">Could not refresh: {error}</p>}
      {notes.length > 0 && <p className="text-sm text-amber-900 bg-amber-50 border border-amber-200 rounded-2xl p-4">Not ready for real calls: {notes.join('; ')}.</p>}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Tile value={o.subscribers} text="Farmers with a plan" />
        <Tile value={o.month} text="Consultations this month" />
        <Tile value={o.to_review} text="Waiting for the agronomist" />
        <Tile value={rupees(o.cost_inr)} text="Estimated cost this month" />
      </div>
      <Calls calls={calls} onOpen={setOpen} />
      <Plans plans={plans} farmers={farmers} onChanged={load} onFarmersChanged={onFarmersChanged} />
      {open && <ConsultationDrawer id={open} onClose={() => setOpen('')} onChanged={load} />}
    </div>
  );
};
