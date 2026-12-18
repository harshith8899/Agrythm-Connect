import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  BellRing,
  PhoneCall,
  MessageSquare,
  History,
  Plus,
  Trash2,
  Send,
  RefreshCw,
  ChevronsDown,
  ChevronsUp,
  Clock,
  CloudSun,
  Sprout,
  Mail,
  Zap,
  SlidersHorizontal,
} from 'lucide-react';
import { getSettings, saveSettings, testEscalationEmail, confirmDialog } from '../utils';

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const fmtMin = (m) => {
  const n = Number(m);
  if (!Number.isFinite(n) || n <= 0) return '0 min';
  if (n >= 60 && n % 60 === 0) return `${n / 60}h`;
  return `${n} min`;
};

const field = 'h-8 px-2.5 rounded-lg border border-slate-200/90 bg-white text-xs text-trust-navy font-medium focus:outline-none focus:ring-2 focus:ring-teal-500/25 focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-400';

const GETS = [
  ['own', 'Own farmers'],
  ['all', 'All escalations'],
  ['backup', 'Backup only'],
];

const CHANNELS = [
  ['whatsapp_email', 'WhatsApp, fallback Email'],
  ['whatsapp', 'WhatsApp only'],
  ['email', 'Email only'],
];

const FLOW_MODES = [
  {
    id: 'testing',
    label: 'Testing',
    badge: '3 min',
    summary: '3 min delay across triggers & retries (FPO ready is immediate). Runs 24/7.',
    patch: { call_mode: 'testing', visit_delay_min: 3, advisory_delay_min: 3, fpo_followup_min: 3, fpo_retry_min: 3, spray_delay_min: 3, fast_retries_3m: true },
  },
  {
    id: 'immediate',
    label: 'Immediate',
    badge: '0 min',
    summary: 'Calls fire immediately on every trigger without waiting. Runs 24/7.',
    patch: { call_mode: 'immediate', visit_delay_min: 0, advisory_delay_min: 0, fpo_followup_min: 0, fpo_retry_min: 0, spray_delay_min: 0, fast_retries_3m: false },
  },
  {
    id: 'production',
    label: 'Production',
    badge: 'Rules',
    summary: 'Visit +4h, Advisory +12h, Delivery +12h/+6h, Next-day Spray, 08:00–20:00.',
    patch: { call_mode: 'production', visit_hours: ['08:00', '20:00'], visit_delay_min: 240, advisory_delay_min: 720, fpo_followup_min: 720, fpo_retry_min: 360, spray_delay_min: -1, attempts: 3, retry_gaps: [30, 60], fast_retries_3m: false },
  },
];

const TYPES = [
  ['weather', 'Weather', CloudSun],
  ['visit', 'Visit', PhoneCall],
  ['advisory', 'Advisory', Sprout],
];

const bothOff = (v, type) => type !== 'weather' && v[`${type}_calls`] === false && v[`${type}_messages`] === false;

const Card = ({ children }) => (
  <section className="bg-slate-50/75 rounded-2xl border border-slate-200/70 shadow-2xs overflow-hidden px-3 py-1">
    {children}
  </section>
);

const Row = ({ icon: Icon, label, hint, children }) => (
  <div className="py-2 flex items-center justify-between gap-2">
    <div className="flex items-center gap-2.5 min-w-0 flex-1">
      {Icon && (
        <span className="w-5 h-5 flex items-center justify-center shrink-0 text-teal-600/45">
          <Icon className="w-4 h-4" />
        </span>
      )}
      <div className="min-w-0">
        <div className="text-xs font-semibold text-trust-navy leading-tight truncate">{label}</div>
        {hint && <div className="text-xs text-slate-400 leading-tight mt-0.5 truncate">{hint}</div>}
      </div>
    </div>
    <div className="flex flex-wrap items-center justify-end gap-1.5 shrink-0">{children}</div>
  </div>
);

/** Compact elevated white capsule track with sliding teal/sage pill thumb. */
const Switch = ({ on, onChange, disabled, label }) => (
  <button
    type="button"
    role="switch"
    aria-checked={on}
    aria-label={label}
    disabled={disabled}
    onClick={() => onChange(!on)}
    className="relative inline-flex items-center h-6 w-10 shrink-0 rounded-full p-0.5 bg-white border border-slate-200/80 shadow-xs transition-all cursor-pointer disabled:cursor-not-allowed disabled:opacity-50"
  >
    <span
      className={`block h-[18px] w-5 rounded-full transition-all duration-200 ${
        on
          ? 'translate-x-[14px] bg-gradient-to-r from-teal-500 to-emerald-500 shadow-2xs'
          : 'translate-x-0 bg-teal-600/25'
      }`}
    />
  </button>
);

const Hours = ({ value, onChange, limits, disabled, label }) => (
  <div className="inline-flex items-center gap-1">
    {[0, 1].map((i) => (
      <React.Fragment key={i}>
        {i === 1 && <span className="text-xs text-slate-400">-</span>}
        <input
          type="time"
          className="h-8 px-2 rounded-lg border border-slate-200/90 bg-white text-xs text-trust-navy font-medium w-[98px] focus:outline-none focus:ring-2 focus:ring-teal-500/25 focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-400"
          value={value[i]}
          min={limits?.[0]}
          max={limits?.[1]}
          disabled={disabled}
          aria-label={`${label}, ${i ? 'end' : 'start'}`}
          onChange={(e) => onChange(i ? [value[0], e.target.value] : [e.target.value, value[1]])}
        />
      </React.Fragment>
    ))}
  </div>
);

const Note = ({ children }) => (
  <p className="my-2 text-xs text-amber-800 bg-amber-50/90 border border-amber-200/80 rounded-xl px-3 py-2">{children}</p>
);

/** Dedicated phone-app minimalist Settings screen. */
export const MobileSettingsView = ({ autoDispatcher, onToggleAutoDispatcher, onSaved }) => {
  const [page, setPage] = useState(null);
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const [section, setSection] = useState('calls');
  const [showAdvancedTiming, setShowAdvancedTiming] = useState(false);

  const show = (p) => {
    setPage(p);
    setDraft(p.values);
  };

  const load = useCallback(async () => {
    setMessage(null);
    try {
      show(await getSettings());
    } catch (err) {
      setMessage({ ok: false, text: `Could not load settings (${err.message}).` });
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
      <div className="bg-slate-50/75 rounded-2xl border border-slate-200/70 p-8 text-center text-sm text-slate-500">
        {message ? (
          <>
            <p className="text-rose-700">{message.text}</p>
            <button type="button" onClick={load} className="mt-3 h-9 px-4 rounded-xl bg-trust-navy text-white text-xs font-semibold cursor-pointer">
              Retry
            </button>
          </>
        ) : 'Loading settings…'}
      </div>
    );
  }

  const locked = !page.can_edit || busy;
  const set = (key, value) => {
    setMessage(null);
    setDraft((d) => ({ ...d, [key]: value }));
  };
  const setContact = (i, part) => set('contacts', draft.contacts.map((c, n) => (n === i ? { ...c, ...part } : c)));

  const save = async () => {
    const resumed = ['visit', 'advisory'].some((t) => bothOff(page.values, t) && !bothOff(draft, t));
    if (resumed && !(await confirmDialog({
      title: 'Send held calls?',
      message: 'Held calls will be sent now (or as messages if calls stay off).',
      confirmLabel: 'Save & resume',
      tone: 'danger',
    }))) return;
    setBusy(true);
    setMessage(null);
    try {
      show(await saveSettings(changes));
      setMessage({ ok: true, text: 'Settings saved.' });
      onSaved?.();
    } catch (err) {
      setMessage({ ok: false, text: err.message });
    } finally {
      setBusy(false);
    }
  };

  const sendTest = async (contact) => {
    if (!(await confirmDialog({
      title: 'Send test email?',
      message: page.email_test_mode ? 'Goes to the team test address.' : `Goes to ${contact.email}.`,
      confirmLabel: 'Send test',
    }))) return;
    setBusy(true);
    try {
      const r = await testEscalationEmail(contact.email);
      setMessage({ ok: true, text: r.test_mode ? 'Test email sent to test address.' : `Test email sent to ${contact.name}.` });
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

  const activeFlow = FLOW_MODES.find((m) => m.id === draft.call_mode);

  return (
    <div className="space-y-2">
      {!page.can_edit && <Note>View only. Admin access required to edit settings.</Note>}

      <div className="grid grid-cols-4 gap-1 p-1 rounded-xl bg-slate-200/70" role="tablist" aria-label="Settings sections">
        {[
          ['calls', 'Calls'],
          ['channels', 'Channels'],
          ['alerts', 'Alerts'],
          ['history', 'History'],
        ].map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={section === id}
            onClick={() => setSection(id)}
            className={`h-8 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
              section === id ? 'bg-white text-trust-navy shadow-2xs' : 'text-slate-600'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {section === 'calls' && (
        <Card>
          {'call_mode' in draft && (
            <div className="py-2.5 space-y-2">
              <div className="flex items-center gap-2.5">
                <span className="w-5 h-5 flex items-center justify-center shrink-0 text-teal-600/45">
                  <Zap className="w-4 h-4" />
                </span>
                <span className="text-xs font-semibold text-trust-navy">Flow mode</span>
              </div>
              <div className="grid grid-cols-3 gap-1 p-1 rounded-xl bg-white border border-slate-200/70 shadow-2xs">
                {FLOW_MODES.map((opt) => {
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
                      className={`py-1.5 px-1.5 rounded-lg text-center transition-all cursor-pointer disabled:opacity-50 ${
                        active ? 'bg-teal-50/90 text-teal-700 ring-1 ring-teal-500/30 shadow-2xs' : 'text-slate-500'
                      }`}
                    >
                      <div className="text-xs font-bold">{opt.label}</div>
                      <div className="text-xs opacity-75">{opt.badge}</div>
                    </button>
                  );
                })}
              </div>
              {activeFlow && <p className="text-xs text-slate-500 pl-7">{activeFlow.summary}</p>}
            </div>
          )}

          <Row icon={CloudSun} label="Daily weather run" hint="Toggles immediately">
            <Switch label="Daily weather run" on={Boolean(autoDispatcher?.enabled)} disabled={locked} onChange={onToggleAutoDispatcher} />
          </Row>

          <Row icon={Clock} label="Daily weather time">
            <input
              type="time"
              className="h-8 px-2 rounded-lg border border-slate-200/90 bg-white text-xs text-trust-navy font-medium w-[98px] focus:outline-none focus:ring-2 focus:ring-teal-500/25 focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-400"
              value={draft.weather_time}
              disabled={locked}
              aria-label="Daily weather call time"
              onChange={(e) => set('weather_time', e.target.value)}
            />
          </Row>

          {'visit_delay_min' in draft && (
            <>
              {showAdvancedTiming && (
                <div className="pt-1.5 pb-1 border-t border-slate-200/60">
                  {draft.visit_hours && (
                    <Row icon={SlidersHorizontal} label="Call window">
                      <Hours label="Visit and advisory calls" value={draft.visit_hours} limits={page.limits.visit_hours} disabled={locked} onChange={(v) => set('visit_hours', v)} />
                    </Row>
                  )}
                  <Row icon={Clock} label="Weather window">
                    <Hours label="Weather retries and callbacks" value={draft.weather_hours} limits={page.limits.weather_hours} disabled={locked} onChange={(v) => set('weather_hours', v)} />
                  </Row>
                  <Row icon={PhoneCall} label="Max attempts">
                    <select className={field} aria-label="Tries" value={draft.attempts} disabled={locked} onChange={(e) => set('attempts', Number(e.target.value))}>
                      {[1, 2, 3].map((n) => <option key={n} value={n}>{n === 1 ? '1 try' : `${n} tries`}</option>)}
                    </select>
                  </Row>
                  {draft.attempts > 1 && (
                    <Row icon={RefreshCw} label="Retry wait (min)" hint={draft.fast_retries_3m ? '3 min fixed' : undefined}>
                      {[0, 1].slice(0, draft.attempts - 1).map((i) => (
                        <input
                          key={i}
                          type="number"
                          inputMode="numeric"
                          min={page.limits.gap[0]}
                          max={page.limits.gap[1]}
                          className={`${field} w-14 text-center`}
                          value={draft.retry_gaps[i]}
                          disabled={locked || Boolean(draft.fast_retries_3m)}
                          aria-label={`Minutes before try ${i + 2}`}
                          onChange={(e) => set('retry_gaps', draft.retry_gaps.map((g, n) => (n === i ? (e.target.value === '' ? '' : Number(e.target.value)) : g)))}
                        />
                      ))}
                    </Row>
                  )}
                  <Row icon={Zap} label="3-min test retries">
                    <Switch label="3-minute retry gaps (testing)" on={Boolean(draft.fast_retries_3m)} disabled={locked} onChange={(v) => set('fast_retries_3m', v)} />
                  </Row>
                  {[
                    ['visit_delay_min', 'Visit ack (min)', page.limits.delay?.[0] ?? 0, page.limits.delay?.[1] ?? 1440],
                    ['advisory_delay_min', 'Advisory wait (min)', page.limits.delay?.[0] ?? 0, page.limits.delay?.[1] ?? 1440],
                    ['fpo_followup_min', 'FPO delivery (min)', page.limits.delay?.[0] ?? 0, page.limits.delay?.[1] ?? 1440],
                    ['fpo_retry_min', 'Delivery retry (min)', page.limits.delay?.[0] ?? 0, page.limits.delay?.[1] ?? 1440],
                    ['spray_delay_min', 'After-spray (min)', page.limits.spray_delay?.[0] ?? -1, page.limits.spray_delay?.[1] ?? 1440],
                  ].map(([key, label, min, max]) => (
                    <Row key={key} icon={Clock} label={label}>
                      <input
                        type="number"
                        inputMode="numeric"
                        min={min}
                        max={max}
                        className={`${field} w-14 text-center`}
                        value={draft[key]}
                        disabled={locked}
                        aria-label={label}
                        onChange={(e) => set(key, e.target.value === '' ? '' : Number(e.target.value))}
                      />
                    </Row>
                  ))}

                  <div className="py-2 grid grid-cols-1 gap-1.5 text-xs">
                    {[
                      ['Visit Ack', fmtMin(draft.visit_delay_min)],
                      ['Advisory', fmtMin(draft.advisory_delay_min)],
                      ['FPO Ready', 'Immediate'],
                      ['Delivery Check', `${fmtMin(draft.fpo_followup_min)} (retry ${fmtMin(draft.fpo_retry_min)})`],
                      ['After-Spray', Number(draft.spray_delay_min) < 0 ? `Next day ${draft.visit_hours?.[0] || '08:00'}` : fmtMin(draft.spray_delay_min)],
                      ['Window', draft.call_mode === 'production' ? `${draft.visit_hours?.[0] || '08:00'}–${draft.visit_hours?.[1] || '20:00'}` : '24/7'],
                    ].map(([k, v]) => (
                      <div key={k} className="flex items-center justify-between px-3 py-1.5 rounded-xl bg-white border border-slate-200/70">
                        <span className="text-slate-500">{k}</span>
                        <span className="font-semibold text-trust-navy">{v}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <button
                type="button"
                onClick={() => setShowAdvancedTiming((s) => !s)}
                aria-expanded={showAdvancedTiming}
                aria-label={showAdvancedTiming ? 'Hide advanced delays' : 'Show advanced delays'}
                className="w-full py-2 flex items-center justify-center text-teal-600/50 hover:text-teal-600 transition-colors cursor-pointer"
              >
                {showAdvancedTiming ? <ChevronsUp className="w-5 h-5" /> : <ChevronsDown className="w-5 h-5" />}
              </button>
            </>
          )}
        </Card>
      )}

      {section === 'channels' && (
        <Card>
          {TYPES.filter(([t]) => `${t}_calls` in draft).map(([t, label, Icon]) => (
            <React.Fragment key={t}>
              <Row icon={Icon} label={`${label} calls`}>
                <Switch label={`${label} calls`} on={draft[`${t}_calls`]} disabled={locked} onChange={(v) => set(`${t}_calls`, v)} />
              </Row>
              <Row icon={MessageSquare} label={`${label} messages`}>
                <Switch label={`${label} messages`} on={draft[`${t}_messages`]} disabled={locked} onChange={(v) => set(`${t}_messages`, v)} />
              </Row>
            </React.Fragment>
          ))}
          <Row icon={Mail} label="Delivery" hint={page.whatsapp_ready ? 'WhatsApp connected' : 'Using email fallback'}>
            {choice('message_channel', 'Send messages by', CHANNELS)}
          </Row>
          {draft.message_channel === 'whatsapp' && !page.whatsapp_ready && (
            <Note>WhatsApp is not connected, so farmers will not receive messages.</Note>
          )}
          {draft.soil_hours && (
            <Row icon={Clock} label="Soil hours">
              <Hours label="Soil test messages" value={draft.soil_hours} limits={page.limits.soil_hours} disabled={locked} onChange={(v) => set('soil_hours', v)} />
            </Row>
          )}
        </Card>
      )}

      {section === 'alerts' && (
        <Card>
          <Row icon={BellRing} label="Escalation emails">
            <Switch label="Email people about escalations" on={draft.notify_on} disabled={locked} onChange={(v) => set('notify_on', v)} />
          </Row>
          <Row icon={SlidersHorizontal} label="Alert trigger">
            {choice('notify_level', 'Which escalations', [['farmer', 'Farmer needs help'], ['all', 'Farmer + failed calls']])}
          </Row>
          <div className="py-2.5 space-y-2">
            <div className="flex items-center gap-2.5">
              <span className="w-5 h-5 flex items-center justify-center shrink-0 text-teal-600/45">
                <Mail className="w-4 h-4" />
              </span>
              <span className="text-xs font-semibold text-trust-navy">Recipients</span>
            </div>
            <datalist id="settings-people">{page.people.map((p) => <option key={p} value={p} />)}</datalist>
            <div className="space-y-2">
              {draft.contacts.map((c, i) => (
                <div key={i} className="flex flex-col gap-1.5 p-2 rounded-xl bg-white border border-slate-200/70">
                  <input className={field} list="settings-people" placeholder="Name" maxLength={80} aria-label="Name" value={c.name} disabled={locked} onChange={(e) => setContact(i, { name: e.target.value })} />
                  <input className={field} type="email" placeholder={page.can_edit ? 'Email' : 'Hidden'} maxLength={120} aria-label="Email" value={c.email} disabled={locked} onChange={(e) => setContact(i, { email: e.target.value })} />
                  <div className="flex items-center justify-between gap-2">
                    <select className={`${field} flex-1`} aria-label="Gets" value={c.gets} disabled={locked} onChange={(e) => setContact(i, { gets: e.target.value })}>
                      {GETS.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
                    </select>
                    {page.can_edit && (
                      <div className="flex gap-1">
                        <button type="button" title="Send test email" aria-label={`Send a test email to ${c.name}`} disabled={locked || 'contacts' in changes || !page.email_ready} onClick={() => sendTest(c)} className="h-7 w-7 rounded-lg text-slate-400 hover:text-trust-navy hover:bg-slate-100 inline-flex items-center justify-center cursor-pointer disabled:opacity-30"><Send className="w-3.5 h-3.5" /></button>
                        <button type="button" title="Remove" aria-label={`Remove ${c.name}`} disabled={locked} onClick={() => set('contacts', draft.contacts.filter((_, n) => n !== i))} className="h-7 w-7 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50 inline-flex items-center justify-center cursor-pointer disabled:opacity-30"><Trash2 className="w-3.5 h-3.5" /></button>
                      </div>
                    )}
                  </div>
                </div>
              ))}
              {page.can_edit && draft.contacts.length < 20 && (
                <button type="button" disabled={locked} onClick={() => set('contacts', [...draft.contacts, { name: '', email: '', gets: 'all' }])} className="h-8 px-3 rounded-xl border border-dashed border-slate-300 text-trust-navy bg-white text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-50">
                  <Plus className="w-3.5 h-3.5" />Add recipient
                </button>
              )}
            </div>
            {!page.email_ready && <Note>Email server is not configured.</Note>}
            {page.email_ready && page.email_test_mode && <Note>Email test mode active (sent to test address).</Note>}
            {page.notices.failed > 0 && <Note>{page.notices.failed} failed alert email(s) — see System Status.</Note>}
          </div>
        </Card>
      )}

      {section === 'history' && (
        <Card>
          {page.history.length === 0 ? (
            <p className="py-6 text-center text-xs text-slate-400">No setting changes recorded yet.</p>
          ) : (
            <div className="divide-y divide-slate-200/50">
              {page.history.map((h, i) => (
                <div key={i} className="py-2.5 text-xs space-y-0.5">
                  <div className="flex items-center gap-2 text-trust-navy">
                    <History className="w-3.5 h-3.5 text-teal-600/45 shrink-0" />
                    <span><b className="font-semibold">{h.what}</b>: {h.old} → {h.new}</span>
                  </div>
                  <div className="text-xs text-slate-400 pl-5">
                    {h.who} · {new Date(h.at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {(dirty || message) && (
        <div className="sticky bottom-20 z-20 bg-white border border-slate-200 rounded-2xl shadow-lg px-3.5 py-2.5 flex items-center justify-between gap-2">
          <p role="status" className={`text-xs font-medium ${message ? (message.ok ? 'text-emerald-700' : 'text-rose-700') : 'text-slate-600'}`}>
            {message ? message.text : 'Unsaved changes'}
          </p>
          {dirty && (
            <div className="flex gap-1.5 shrink-0">
              <button type="button" disabled={busy} onClick={() => { setDraft(page.values); setMessage(null); }} className="h-8 px-3 rounded-xl bg-slate-100 text-slate-700 text-xs font-semibold cursor-pointer disabled:opacity-50">
                Undo
              </button>
              <button type="button" disabled={busy} onClick={save} className="h-8 px-3.5 rounded-xl bg-gradient-to-r from-teal-500 to-emerald-500 text-white text-xs font-semibold cursor-pointer disabled:opacity-50 inline-flex items-center gap-1.5">
                {busy && <RefreshCw className="w-3 h-3 animate-spin" />}Save
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
