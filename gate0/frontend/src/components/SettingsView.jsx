import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { BellRing, PhoneCall, PauseCircle, MessageSquare, History, Plus, Trash2, Send, RefreshCw } from 'lucide-react';
import { getSettings, saveSettings, testEscalationEmail, confirmDialog } from '../utils';

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const fmtMin = (m) => {
  const n = Number(m);
  if (n === -1) return 'T+1: bill by 9 PM next day, else call 8 AM the day after';
  if (!Number.isFinite(n) || n <= 0) return 'Immediate (0 min)';
  if (n >= 60 && n % 60 === 0) return `+${n / 60}h (${n} min)`;
  return `+${n} min`;
};
const fmtCheck = (m) => {
  const n = Number(m);
  if (n <= 0) return n < 0 ? 'The next morning' : 'The next morning (Immediate mode)';
  if (n % 60) return n === 1 ? '1 minute after' : `${n} minutes after`;
  return n === 60 ? '1 hour after' : `${n / 60} hours after`;
};
const CHECK_TIMES = [-1, 60, 120, 180, 240, 360, 480, 720, 1440];
const isShortCheck = (m) => Number(m) > 0 && Number(m) < 60;
const field = 'h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-trust-green/30 focus:border-trust-green disabled:bg-slate-50 disabled:text-slate-400';

const GETS = [
  ['own', 'Their own farmers'],
  ['all', 'Every escalation'],
  ['backup', 'Backup: when nobody else is told'],
];
const CHANNELS = [
  ['whatsapp_email', 'WhatsApp first, email if it fails'],
  ['whatsapp', 'WhatsApp only'],
  ['email', 'Email only'],
];

const Card = ({ icon: Icon, title, text, children }) => (
  <section className="bg-white rounded-2xl border border-slate-200/80 shadow-2xs">
    <div className="px-4 sm:px-6 py-4 border-b border-slate-100 flex items-start gap-3">
      <span className="w-9 h-9 rounded-xl bg-emerald-50 text-trust-green flex items-center justify-center shrink-0"><Icon className="w-4 h-4" /></span>
      <div>
        <h2 className="text-sm font-bold text-slate-900">{title}</h2>
        <p className="text-xs text-slate-500 mt-0.5">{text}</p>
      </div>
    </div>
    <div className="px-4 sm:px-6 divide-y divide-slate-100">{children}</div>
  </section>
);

const Row = ({ label, hint, children }) => (
  <div className="py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
    <div className="min-w-0 sm:max-w-md">
      <div className="text-sm font-semibold text-slate-800">{label}</div>
      {hint && <div className="text-xs text-slate-500 mt-0.5">{hint}</div>}
    </div>
    <div className="flex flex-wrap items-center gap-2 shrink-0">{children}</div>
  </div>
);

const Switch = ({ on, onChange, disabled, label, onText = 'On', offText = 'Off' }) => (
  <button
    type="button"
    role="switch"
    aria-checked={on}
    aria-label={label}
    disabled={disabled}
    onClick={() => onChange(!on)}
    className="inline-flex items-center gap-2.5 min-h-[40px] cursor-pointer disabled:cursor-not-allowed disabled:opacity-50"
  >
    <span className={`text-xs font-semibold ${on ? 'text-trust-green' : 'text-slate-500'}`}>{on ? onText : offText}</span>
    <span className={`w-11 h-6 rounded-full p-0.5 transition-colors ${on ? 'bg-trust-green' : 'bg-slate-300'}`}>
      <span className={`block w-5 h-5 rounded-full bg-white shadow transition-transform ${on ? 'translate-x-5' : ''}`} />
    </span>
  </button>
);

// times when a farmer is asleep: Save asks first (user, 26 Dec 2026)
const isNight = (t) => Boolean(t) && (t < '06:00' || t > '21:00');
const overMidnight = (h) => Boolean(h?.[0] && h?.[1]) && h[1] < h[0];
const ringsAtNight = (h) => Array.isArray(h) && (isNight(h[0]) || isNight(h[1]) || overMidnight(h));

const Hours = ({ value, onChange, limits, disabled, label }) => (
  <>
    {[0, 1].map((i) => (
      <React.Fragment key={i}>
        {i === 1 && <span className="text-xs text-slate-500">to</span>}
        <input
          type="time"
          className={field}
          value={value[i]}
          min={limits?.[0]}
          max={limits?.[1]}
          disabled={disabled}
          aria-label={`${label}, ${i ? 'end' : 'start'}`}
          onChange={(e) => onChange(i ? [value[0], e.target.value] : [e.target.value, value[1]])}
        />
      </React.Fragment>
    ))}
  </>
);

// each type of call: its call switch and its message switch are separate (user, 13 Dec 2026)
const TYPES = [
  ['weather', 'Weather', 'The daily weather call, its retries and the callbacks farmers ask for.'],
  ['visit', 'Visit', 'After a farm visit.'],
  ['advisory', 'Advisory', 'The advisory, products ready and after-spray calls.'],
];
const outcome = (type, calls, messages) => {
  if (calls && messages) return 'The call goes, then the message after it.';
  if (calls) return 'Only the call. No message after it.';
  if (messages) return 'No call. The message goes at the time the call would have gone.';
  return type === 'weather' ? 'Nothing goes.' : 'Nothing goes. The calls wait here and go out when you switch one on again.';
};
const bothOff = (v, type) => type !== 'weather' && v[`${type}_calls`] === false && v[`${type}_messages`] === false;

const Note = ({ children }) => (
  <p className="my-4 text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-xl px-3 py-2">{children}</p>
);

/** What the team may change without a new release. Nothing is changed until Save is pressed. */
export const SettingsView = ({ autoDispatcher, onToggleAutoDispatcher, onSaved }) => {
  const [page, setPage] = useState(null);
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(false);
  const [checkTyped, setCheckTyped] = useState(false); // the check call's time is typed in minutes
  const [message, setMessage] = useState(null); // { ok, text }

  const show = (p) => {
    setPage(p);
    setDraft(p.values);
  };
  const load = useCallback(async () => {
    setMessage(null);
    try {
      show(await getSettings());
    } catch (err) {
      setMessage({ ok: false, text: `The settings could not be loaded (${err.message}).` });
    }
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  const changes = useMemo(() => {
    if (!page || !draft) return {};
    return Object.fromEntries(Object.entries(draft).filter(([k, v]) => !same(v, page.values[k])));
  }, [page, draft]);
  const dirty = Object.keys(changes).length > 0;

  if (!draft) {
    return (
      <div className="bg-white rounded-2xl border border-slate-200/80 p-8 text-center text-sm text-slate-500">
        {message ? (
          <>
            <p className="text-rose-700">{message.text}</p>
            <button type="button" onClick={load} className="mt-3 h-9 px-4 rounded-xl bg-trust-navy text-white text-xs font-semibold cursor-pointer">Try again</button>
          </>
        ) : 'Loading settings…'}
      </div>
    );
  }

  const locked = !page.can_edit || busy;
  const customCheck = checkTyped || draft.spray_delay_min === '' || (draft.spray_delay_min !== 0 && !CHECK_TIMES.includes(draft.spray_delay_min));
  const set = (key, value) => {
    setMessage(null);
    setDraft((d) => ({ ...d, [key]: value }));
  };
  const setContact = (i, part) => set('contacts', draft.contacts.map((c, n) => (n === i ? { ...c, ...part } : c)));

  const save = async () => {
    const resumed = ['visit', 'advisory'].some((t) => bothOff(page.values, t) && !bothOff(draft, t));
    if (resumed && !(await confirmDialog({
      title: 'Send the waiting calls?',
      message: 'Calls that were held will go out now (or as messages, if calls stay off), or when the call hours next start.',
      confirmLabel: 'Resume and save',
      tone: 'danger',
    }))) return;
    if (isShortCheck(changes.spray_delay_min) && !(await confirmDialog({
      title: 'Use this short time for the check call?',
      message: `The "Did you spray?" call will go ${fmtCheck(changes.spray_delay_min).replace(' after', '')} after the time the farmer says he will spray, or after the advisory call when he says no time. Check calls already waiting move too, and can go out right away.`,
      confirmLabel: 'Use it and save',
      tone: 'danger',
    }))) return;
    const night = [
      ringsAtNight(changes.visit_hours) && `from ${changes.visit_hours[0]} to ${changes.visit_hours[1]}${overMidnight(changes.visit_hours) ? ' the next day' : ''}`,
      isNight(changes.evening_call) && `at ${changes.evening_call}, all the day's calls together`,
    ].filter(Boolean);
    if (night.length && !(await confirmDialog({
      title: 'Ring farmers at night?',
      message: `Observation and advisory calls, retries and "Did you spray?" calls can ring ${night.join(', and ')}. Every farmer with a real number is rung at these times, not only your test number. Set the day hours again after testing.`,
      confirmLabel: 'Allow and save',
      tone: 'danger',
    }))) return;
    setBusy(true);
    setMessage(null);
    try {
      show(await saveSettings(changes));
      setMessage({ ok: true, text: 'Saved. The new settings are already in use.' });
      onSaved?.();
    } catch (err) {
      setMessage({ ok: false, text: err.message });
    } finally {
      setBusy(false);
    }
  };

  const sendTest = async (contact) => {
    if (!(await confirmDialog({
      title: 'Send a test email?',
      message: page.email_test_mode ? 'It goes to the team\'s test address, because the server is in email test mode.' : `It goes to ${contact.email}.`,
      confirmLabel: 'Send test',
    }))) return;
    setBusy(true);
    try {
      const r = await testEscalationEmail(contact.email);
      setMessage({ ok: true, text: r.test_mode ? 'Test email sent to the team\'s test address.' : `Test email sent to ${contact.name}.` });
    } catch (err) {
      setMessage({ ok: false, text: err.message });
    } finally {
      setBusy(false);
    }
  };

  const choice = (k, label, options) => (
    <select className={`${field} max-w-full`} value={draft[k]} disabled={locked} aria-label={label} onChange={(e) => set(k, e.target.value)}>
      {options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
    </select>
  );

  const bar = (dirty || message) && (
    <div className="sticky bottom-20 lg:bottom-4 z-20 bg-white border border-slate-200 rounded-2xl shadow-lg px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <p role="status" className={`text-sm font-medium ${message ? (message.ok ? 'text-emerald-700' : 'text-rose-700') : 'text-slate-600'}`}>
        {message ? message.text : 'You have changes that are not saved.'}
      </p>
      {dirty && (
        <div className="flex gap-2">
          <button type="button" disabled={busy} onClick={() => { setDraft(page.values); setMessage(null); }} className="h-10 px-4 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 text-sm font-semibold cursor-pointer disabled:opacity-50">Undo</button>
          <button type="button" disabled={busy} onClick={save} className="h-10 px-5 rounded-xl bg-trust-green hover:bg-emerald-800 text-white text-sm font-semibold cursor-pointer disabled:opacity-50 inline-flex items-center gap-2">
            {busy && <RefreshCw className="w-3.5 h-3.5 animate-spin" />}Save
          </button>
        </div>
      )}
    </div>
  );

  return (
    <div className="space-y-4 sm:space-y-6">
      {!page.can_edit && <Note>You can look at the settings. Only an administrator can change them.</Note>}

      <Card icon={BellRing} title="Escalations" text="Who gets an email when a farmer needs a person's help.">
        <Row label="Email people about escalations" hint="The email names the farmer and the problem. It never shows a phone number.">
          <Switch label="Email people about escalations" on={draft.notify_on} disabled={locked} onChange={(v) => set('notify_on', v)} />
        </Row>
        <Row label="Which ones">
          {choice('notify_level', 'Which escalations', [['farmer', 'Only when a farmer needs help'], ['all', 'Also calls that failed for technical reasons']])}
        </Row>
        <div className="py-4">
          <div className="text-sm font-semibold text-slate-800">People</div>
          <p className="text-xs text-slate-500 mt-0.5">For &ldquo;Their own farmers&rdquo;, write the agronomist&apos;s name exactly as it appears in Trust AI.</p>
          <datalist id="settings-people">{page.people.map((p) => <option key={p} value={p} />)}</datalist>
          <div className="mt-3 space-y-3">
            {draft.contacts.map((c, i) => (
              <div key={i} className="flex flex-col md:flex-row gap-2 md:items-center p-3 md:p-0 rounded-xl bg-slate-50 md:bg-transparent">
                <input className={`${field} md:flex-1 min-w-0`} list="settings-people" placeholder="Name" maxLength={80} aria-label="Name" value={c.name} disabled={locked} onChange={(e) => setContact(i, { name: e.target.value })} />
                <input className={`${field} md:flex-1 min-w-0`} type="email" placeholder={page.can_edit ? 'Email' : 'Hidden'} maxLength={120} aria-label="Email" value={c.email} disabled={locked} onChange={(e) => setContact(i, { email: e.target.value })} />
                <select className={field} aria-label="Gets" value={c.gets} disabled={locked} onChange={(e) => setContact(i, { gets: e.target.value })}>
                  {GETS.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
                </select>
                {page.can_edit && (
                  <div className="flex gap-1">
                    <button type="button" title="Send a test email" aria-label={`Send a test email to ${c.name}`} disabled={locked || 'contacts' in changes || !page.email_ready} onClick={() => sendTest(c)} className="h-10 w-10 rounded-xl text-slate-500 hover:bg-slate-100 inline-flex items-center justify-center cursor-pointer disabled:opacity-30 disabled:cursor-not-allowed"><Send className="w-4 h-4" /></button>
                    <button type="button" title="Remove" aria-label={`Remove ${c.name}`} disabled={locked} onClick={() => set('contacts', draft.contacts.filter((_, n) => n !== i))} className="h-10 w-10 rounded-xl text-slate-500 hover:bg-rose-50 hover:text-rose-700 inline-flex items-center justify-center cursor-pointer disabled:opacity-30"><Trash2 className="w-4 h-4" /></button>
                  </div>
                )}
              </div>
            ))}
            {page.can_edit && draft.contacts.length < 20 && (
              <button type="button" disabled={locked} onClick={() => set('contacts', [...draft.contacts, { name: '', email: '', gets: 'all' }])} className="h-10 px-4 rounded-xl border border-dashed border-slate-300 text-slate-700 hover:bg-slate-50 text-sm font-semibold inline-flex items-center gap-2 cursor-pointer disabled:opacity-50">
                <Plus className="w-4 h-4" />Add a person
              </button>
            )}
          </div>
          {!page.email_ready && <Note>Email is not set up on this server, so nothing is sent yet.</Note>}
          {page.email_ready && page.email_test_mode && <Note>Email test mode is on: every escalation email goes to the team&apos;s test address, not to these people.</Note>}
          {page.notices.failed > 0 && <Note>{page.notices.failed} escalation email{page.notices.failed === 1 ? '' : 's'} could not be sent. The reason is in System Status.</Note>}
        </div>
      </Card>

      <Card icon={PhoneCall} title="Calls" text="When the system calls farmers by itself. A call placed with the Call button can go at any time.">
        {/* every mode on every server (user, 18 Dec 2026); only the local demo also rings outside the calling hours */}
        {'call_mode' in draft && (
          <div className="py-4">
            <div className="mb-3">
              <div className="text-sm font-semibold text-slate-800">Call flow mode</div>
              <div className="text-xs text-slate-500 mt-0.5">Choose one of the 3 call flows and click Save at the bottom to apply.</div>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
              {[
                {
                  id: 'testing',
                  title: '1. Testing (3-min flow)',
                  desc: `3 min delay on observation, advisory, FPO delivery and after-spray calls and retries. FPO Products Ready is immediate. ${page.modes_skip_hours ? 'Runs 24/7.' : 'Only inside the calling hours.'}`,
                  patch: { call_mode: 'testing', visit_delay_min: 3, advisory_delay_min: 3, fpo_followup_min: 3, fpo_retry_min: 3, spray_delay_min: 3, fast_retries_3m: true },
                },
                {
                  id: 'immediate',
                  title: '2. Immediate (Immediate flow)',
                  desc: `Calls at once (0 min) on every trigger, without waiting. ${page.modes_skip_hours ? 'Runs 24/7.' : 'Only inside the calling hours.'}`,
                  patch: { call_mode: 'immediate', visit_delay_min: 0, advisory_delay_min: 0, fpo_followup_min: 0, fpo_retry_min: 0, spray_delay_min: 0, fast_retries_3m: false },
                },
                {
                  id: 'production',
                  title: '3. Production (Original flow)',
                  desc: 'Observation +4h, Advisory +12h, FPO Ready 0m, Delivery +12h/+6h, "Did you spray?" 6h after his time, retries 30m/60m, 08:00–20:00.',
                  patch: { call_mode: 'production', visit_hours: ['08:00', '20:00'], visit_delay_min: 240, advisory_delay_min: -1, fpo_followup_min: 720, fpo_retry_min: 360, spray_delay_min: 360, attempts: 3, retry_gaps: [30, 60], fast_retries_3m: false },
                },
              ].map((opt) => {
                const active = draft.call_mode === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    disabled={locked}
                    aria-pressed={active}
                    onClick={() => {
                      setMessage(null);
                      setDraft((d) => ({ ...d, ...opt.patch }));
                    }}
                    className={`text-left p-3.5 rounded-xl border transition-all cursor-pointer disabled:opacity-50 ${
                      active
                        ? 'border-trust-green bg-emerald-50/80 ring-2 ring-trust-green/20 shadow-2xs'
                        : 'border-slate-200 bg-slate-50/70 hover:bg-slate-100/80'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className={`text-xs font-bold ${active ? 'text-trust-green' : 'text-slate-800'}`}>{opt.title}</span>
                      <span className={`w-2.5 h-2.5 rounded-full shrink-0 ${active ? 'bg-trust-green' : 'bg-slate-300'}`} />
                    </div>
                    <p className="text-[11px] leading-relaxed text-slate-600 mt-1.5">{opt.desc}</p>
                  </button>
                );
              })}
            </div>
          </div>
        )}
        {'evening_call' in draft && (
          <Row
            label="All the day's calls at one time"
            hint={draft.evening_call
              ? `Every farmer gets one call at ${draft.evening_call}: the day's visit observations, advisory and products ready at the FPO, for all their plots, and one message after it. Farmers are called at the same time, without waiting for the FPO. Leave empty to call as each one comes in.`
              : 'Off: each observation and advisory is called on its own, after the waits below. Set a time (e.g. 19:00) for one call per farmer at that time.'}
          >
            <div className="flex items-center gap-2">
              <input type="time" className={`${field} w-32`} value={draft.evening_call || ''} disabled={locked}
                aria-label="All the day's calls at one time" onChange={(e) => set('evening_call', e.target.value)} />
              {draft.evening_call && (
                <button type="button" disabled={locked} onClick={() => set('evening_call', '')}
                  className="h-10 px-3 rounded-xl border border-slate-200 text-sm text-slate-600 hover:bg-slate-50 cursor-pointer disabled:opacity-50">Off</button>
              )}
            </div>
          </Row>
        )}
        {draft.visit_hours && (
          <Row
            label="Observation and advisory calls"
            hint={draft.call_mode === 'production' || !page.modes_skip_hours ? `Calls planned outside these hours move to the next start. Any time can be set, also at night.${overMidnight(draft.visit_hours) ? ' These hours run over midnight, to the next day.' : ''}` : 'Bypassed in Testing and Immediate modes so calls run 24/7; used in Production.'}
          >
            <Hours label="Observation and advisory calls" value={draft.visit_hours} limits={page.limits.visit_hours} disabled={locked} onChange={(v) => set('visit_hours', v)} />
          </Row>
        )}
        {'visit_delay_min' in draft && (
          <>
            <Row label="Observation call delay (minutes)" hint="Wait after Visit done before placing the observation call (3 = test, 0 = immediate, 240 = 4h prod). Cancelled if Advisory is approved first.">
              <input
                type="number"
                inputMode="numeric"
                min={page.limits.delay?.[0] ?? 0}
                max={page.limits.delay?.[1] ?? 1440}
                className={`${field} w-28`}
                value={draft.visit_delay_min}
                disabled={locked}
                aria-label="Observation call delay (minutes)"
                onChange={(e) => set('visit_delay_min', e.target.value === '' ? '' : Number(e.target.value))}
              />
            </Row>
            <Row label="Advisory wait for FPO (minutes)" hint="-1 = T+1 rule: the FPO has until 9 PM the next day for the bill; no bill, the farmer is called at 8 AM the day after (production). 3 = test, 0 = immediate. A bill in time calls the farmer at once.">
              <input
                type="number"
                inputMode="numeric"
                min={-1}
                max={page.limits.delay?.[1] ?? 1440}
                className={`${field} w-28`}
                value={draft.advisory_delay_min}
                disabled={locked}
                aria-label="Advisory wait for FPO (minutes)"
                onChange={(e) => set('advisory_delay_min', e.target.value === '' ? '' : Number(e.target.value))}
              />
            </Row>
            <Row label="FPO delivery follow-up delay (minutes)" hint="Wait after FPO bill call before asking whether products were delivered (3 = test, 0 = immediate, 720 = 12h prod).">
              <input
                type="number"
                inputMode="numeric"
                min={page.limits.delay?.[0] ?? 0}
                max={page.limits.delay?.[1] ?? 1440}
                className={`${field} w-28`}
                value={draft.fpo_followup_min}
                disabled={locked}
                aria-label="FPO delivery follow-up delay (minutes)"
                onChange={(e) => set('fpo_followup_min', e.target.value === '' ? '' : Number(e.target.value))}
              />
            </Row>
            <Row label="FPO delivery retry delay (minutes)" hint="Wait before retrying if farmer says products are not delivered yet (3 = test, 360 = 6h prod).">
              <input
                type="number"
                inputMode="numeric"
                min={page.limits.delay?.[0] ?? 0}
                max={page.limits.delay?.[1] ?? 1440}
                className={`${field} w-28`}
                value={draft.fpo_retry_min}
                disabled={locked}
                aria-label="FPO delivery retry delay (minutes)"
                onChange={(e) => set('fpo_retry_min', e.target.value === '' ? '' : Number(e.target.value))}
              />
            </Row>
            <Row label="&ldquo;Did you spray?&rdquo; call" hint={isShortCheck(draft.spray_delay_min)
              ? <span className="text-amber-700">For testing. Counted from the time the farmer says he will spray. No clock time said: from the advisory call. Outside the calling hours it moves to the next start.</span>
              : 'Counted from the day and time the farmer says he will spray. No time said: from the advisory call. Only a day said: the morning after that day. Outside the calling hours it moves to the next start.'}>
              <select
                className={field}
                aria-label="Did you spray call"
                value={customCheck ? 'custom' : draft.spray_delay_min}
                disabled={locked}
                onChange={(e) => {
                  setCheckTyped(e.target.value === 'custom');
                  if (e.target.value !== 'custom') set('spray_delay_min', Number(e.target.value));
                  else if (Number(draft.spray_delay_min) < 1) set('spray_delay_min', 60);
                }}
              >
                {[...CHECK_TIMES, ...(draft.spray_delay_min === 0 ? [0] : [])].map((m) => <option key={m} value={m}>{fmtCheck(m)}</option>)}
                <option value="custom">Custom time</option>
              </select>
              {customCheck && (
                <label className="flex items-center gap-2 text-sm text-slate-600">
                  <input
                    type="number"
                    inputMode="numeric"
                    min={1}
                    max={page.limits.delay?.[1] ?? 1440}
                    className={`${field} w-24`}
                    value={draft.spray_delay_min}
                    disabled={locked}
                    aria-label="Did you spray call, minutes after"
                    onChange={(e) => set('spray_delay_min', e.target.value === '' ? '' : Number(e.target.value))}
                  />
                  minutes
                </label>
              )}
            </Row>
            <Row label="3-minute retry gaps (testing)" hint="When on, no-answer/busy retries wait 3 minutes instead of the 10–240 minute production gaps.">
              <Switch label="3-minute retry gaps (testing)" on={Boolean(draft.fast_retries_3m)} disabled={locked} onChange={(v) => set('fast_retries_3m', v)} />
            </Row>
            <div className="py-4">
              <div className="mb-3">
                <div className="text-sm font-semibold text-slate-800">Call triggers &amp; timing rules</div>
                <div className="text-xs text-slate-500">Live summary of all 6 call flows based on the settings above (click Save to apply).</div>
              </div>
              <div className="overflow-x-auto rounded-xl border border-slate-200">
                <table className="w-full text-left border-collapse text-xs">
                  <thead className="bg-slate-50 text-slate-600">
                    <tr>
                      <th className="py-2 px-3 font-semibold border-b border-slate-200">Call Type</th>
                      <th className="py-2 px-3 font-semibold border-b border-slate-200">Trigger</th>
                      <th className="py-2 px-3 font-semibold border-b border-slate-200">Active Timing</th>
                      <th className="py-2 px-3 font-semibold border-b border-slate-200">Rules</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-slate-700">
                    <tr>
                      <td className="py-2 px-3 font-medium">1. Observation call</td>
                      <td className="py-2 px-3">Visit done</td>
                      <td className="py-2 px-3">{fmtMin(draft.visit_delay_min)}</td>
                      <td className="py-2 px-3">Needs observations; cancelled &amp; replaced immediately if Advisory is approved first.</td>
                    </tr>
                    <tr>
                      <td className="py-2 px-3 font-medium">2. Advisory Call</td>
                      <td className="py-2 px-3">Approve Advisory</td>
                      <td className="py-2 px-3">Immediate if replacing ack; else {fmtMin(draft.advisory_delay_min)}</td>
                      <td className="py-2 px-3">Checks procurement first (max 3 &ldquo;no&rdquo; checks); enforces advisory guardrails.</td>
                    </tr>
                    <tr>
                      <td className="py-2 px-3 font-medium">3. FPO Products Ready</td>
                      <td className="py-2 px-3">Save Bill / Approve Bill</td>
                      <td className="py-2 px-3">Immediate (0 min)</td>
                      <td className="py-2 px-3">Always fires immediately on Products Ready; mismatched bills hold for agronomist review.</td>
                    </tr>
                    <tr>
                      <td className="py-2 px-3 font-medium">4. FPO Delivery Follow-up</td>
                      <td className="py-2 px-3">After FPO bill call</td>
                      <td className="py-2 px-3">{fmtMin(draft.fpo_followup_min)} (retry {fmtMin(draft.fpo_retry_min)})</td>
                      <td className="py-2 px-3">Confirms delivery &amp; explains advisory usage (manual test triggers on bill card).</td>
                    </tr>
                    <tr>
                      <td className="py-2 px-3 font-medium">5. After-Spray Check</td>
                      <td className="py-2 px-3">Advisory understood</td>
                      <td className="py-2 px-3">{fmtCheck(draft.spray_delay_min)}</td>
                      <td className="py-2 px-3">Planned once per advisory; asks if sprayed &amp; escalates high dose / extra mix.</td>
                    </tr>
                    <tr>
                      <td className="py-2 px-3 font-medium">6. Retries &amp; Window</td>
                      <td className="py-2 px-3">No answer / Manual Call</td>
                      <td className="py-2 px-3">
                        {draft.attempts === 1
                          ? '1 try'
                          : draft.fast_retries_3m
                            ? `${draft.attempts} tries (${Array(draft.attempts - 1).fill('3m').join(', ')})`
                            : `${draft.attempts} tries (${(draft.retry_gaps || []).slice(0, draft.attempts - 1).join('m, ')}m)`}
                      </td>
                      <td className="py-2 px-3">
                        {draft.call_mode === 'production' || !page.modes_skip_hours
                          ? `Window ${draft.visit_hours?.[0] || '08:00'}–${draft.visit_hours?.[1] || '20:00'}`
                          : 'Runs 24/7 (window bypassed)'}; manual Call button bypasses delays.
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
          </>
        )}
        <Row label="Weather retries and callbacks" hint="Weather calls outside these hours are not made.">
          <Hours label="Weather retries and callbacks" value={draft.weather_hours} limits={page.limits.weather_hours} disabled={locked} onChange={(v) => set('weather_hours', v)} />
        </Row>
        <Row label="Daily weather call time" hint="A time already past today starts tomorrow.">
          <input type="time" className={field} value={draft.weather_time} disabled={locked} aria-label="Daily weather call time" onChange={(e) => set('weather_time', e.target.value)} />
        </Row>
        <Row label="Tries when a farmer does not answer" hint="The first call counts as one.">
          <select className={field} aria-label="Tries" value={draft.attempts} disabled={locked} onChange={(e) => set('attempts', Number(e.target.value))}>
            {[1, 2, 3].map((n) => <option key={n} value={n}>{n === 1 ? '1 call, no retry' : `${n} calls`}</option>)}
          </select>
        </Row>
        {draft.attempts > 1 && (
          <Row
            label="Wait between tries, in minutes"
            hint={draft.fast_retries_3m ? 'Overridden by 3-minute retry gaps (testing) above.' : `From ${page.limits.gap[0]} to ${page.limits.gap[1]}.`}
          >
            {[0, 1].slice(0, draft.attempts - 1).map((i) => (
              <input key={i} type="number" inputMode="numeric" min={page.limits.gap[0]} max={page.limits.gap[1]} className={`${field} w-24`} value={draft.retry_gaps[i]} disabled={locked || Boolean(draft.fast_retries_3m)} aria-label={`Minutes before try ${i + 2}`} onChange={(e) => set('retry_gaps', draft.retry_gaps.map((g, n) => (n === i ? (e.target.value === '' ? '' : Number(e.target.value)) : g)))} />
            ))}
          </Row>
        )}
      </Card>

      <Card icon={PauseCircle} title="Calls and messages" text="Switch calls and messages on or off for each type, separately. A call placed with the Call button always goes.">
        <Row label="Daily weather run" hint={`Starts the day's weather calls or messages at ${draft.weather_time}. The same switch as at the top of the page; it changes at once, without Save.`}>
          <Switch label="Daily weather run" on={Boolean(autoDispatcher?.enabled)} disabled={locked} onChange={onToggleAutoDispatcher} />
        </Row>
        {TYPES.filter(([t]) => `${t}_calls` in draft).map(([t, label, hint]) => (
          <div key={t} className="py-4">
            <div className="text-sm font-semibold text-slate-800">{label}</div>
            <div className="text-xs text-slate-500 mt-0.5">{hint}</div>
            <div className="mt-2 flex flex-wrap gap-x-8 gap-y-1">
              {['calls', 'messages'].map((x) => (
                <div key={x} className="flex items-center gap-3">
                  <span className="text-sm text-slate-700 w-20">{x === 'calls' ? 'Calls' : 'Messages'}</span>
                  <Switch label={`${label} ${x}`} on={draft[`${t}_${x}`]} disabled={locked} onChange={(v) => set(`${t}_${x}`, v)} />
                </div>
              ))}
            </div>
            <p className={`mt-2 text-xs font-medium ${draft[`${t}_calls`] || draft[`${t}_messages`] ? 'text-trust-green' : 'text-amber-700'}`}>
              {outcome(t, draft[`${t}_calls`], draft[`${t}_messages`])}
            </p>
          </div>
        ))}
      </Card>

      <Card icon={MessageSquare} title="Messages to farmers" text="How messages reach farmers, and when soil test messages go.">
        <Row label="Send messages by" hint={page.whatsapp_ready ? 'WhatsApp is connected.' : 'WhatsApp is not connected yet, so email is used where a farmer has one.'}>
          {choice('message_channel', 'Send messages by', CHANNELS)}
        </Row>
        {draft.message_channel === 'whatsapp' && !page.whatsapp_ready && <Note>WhatsApp is not connected, so farmers get no message with this choice.</Note>}
        {draft.soil_hours && (
          <Row label="Soil test messages" hint="Always on WhatsApp. The first message and the reminders go only in these hours.">
            <Hours label="Soil test messages" value={draft.soil_hours} limits={page.limits.soil_hours} disabled={locked} onChange={(v) => set('soil_hours', v)} />
          </Row>
        )}
      </Card>

      <Card icon={History} title="Recent changes" text="Who changed what, newest first.">
        {page.history.length === 0 && <p className="py-4 text-sm text-slate-500">Nobody has changed a setting yet.</p>}
        {page.history.map((h, i) => (
          <div key={i} className="py-3 text-sm flex flex-col sm:flex-row sm:justify-between gap-1">
            <span className="text-slate-800 min-w-0"><b className="font-semibold">{h.what}</b>: {h.old} → {h.new}</span>
            <span className="text-xs text-slate-500 shrink-0">{h.who} · {new Date(h.at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}</span>
          </div>
        ))}
      </Card>

      {bar}
    </div>
  );
};
