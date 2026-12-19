import React, { useEffect, useRef, useState } from 'react';
import { Download, Loader2, Volume2, X } from 'lucide-react';
import { getAdminUser, getConsultation, getConsultationRecording, getConsultationTranscript, reviewConsultation } from '../utils';
import { LANGUAGES, Pill, RESULT, REVIEW, callTime, rupees } from './consultationParts';

const Section = ({ title, children }) => (
  <section className="bg-white rounded-2xl border border-slate-200/80 p-4 sm:p-5 space-y-3">
    <h3 className="text-sm font-bold text-slate-900">{title}</h3>
    {children}
  </section>
);

const field = 'w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:outline-hidden focus:bg-white focus:border-trust-navy';
const primary = 'h-10 px-4 rounded-xl bg-trust-navy text-white text-sm font-semibold hover:bg-slate-800 disabled:opacity-50 cursor-pointer';
const plain = 'h-10 px-4 rounded-xl inline-flex items-center gap-1.5 bg-white border border-slate-200 text-slate-700 text-sm font-semibold hover:bg-slate-50 disabled:opacity-50 cursor-pointer';

const Recording = ({ call }) => {
  const [state, setState] = useState({ url: '', note: '', busy: false });
  useEffect(() => () => { if (state.url) URL.revokeObjectURL(state.url); }, [state.url]);
  if (!call.recording) {
    const why = call.simulated ? 'A simulated call has no recording.'
      : call.record === 'waiting' ? 'Waiting for Sarvam to send the record of this call.'
        : 'Sarvam sent no record of this call. What was asked and answered is kept above.';
    return <p className="text-sm text-slate-500">{why}</p>;
  }
  if (!call.can_download) return <p className="text-sm text-slate-500">Recorded. Only an administrator can open the recording.</p>;
  const load = async () => {
    setState({ url: '', note: 'Loading…', busy: true });
    try {
      setState({ url: await getConsultationRecording(call.consultation_id), note: '', busy: false });
    } catch (err) {
      setState({ url: '', note: err.message, busy: false });
    }
  };
  return state.url ? (
    <div className="space-y-2">
      <audio controls src={state.url} className="w-full" aria-label="Recording of the call" />
      <a href={state.url} download={`${call.consultation_id}.wav`} className="inline-flex items-center gap-1.5 text-sm font-semibold text-trust-navy underline"><Download className="w-4 h-4" />Download the recording</a>
    </div>
  ) : (
    <div className="flex flex-wrap items-center gap-3">
      <button type="button" onClick={load} disabled={state.busy} className={plain}><Volume2 className="w-4 h-4" />Load the recording</button>
      <span role="status" className="text-sm text-slate-500">{state.note}</span>
    </div>
  );
};

const Transcript = ({ call }) => {
  const [open, setOpen] = useState(false);
  const [again, setAgain] = useState(0);
  const [got, setGot] = useState(call.transcript.length ? { turns: call.transcript } : null);
  useEffect(() => {
    if (!open || got) return undefined;
    let on = true;
    getConsultationTranscript(call.consultation_id).then((r) => on && setGot(r))
      .catch((err) => on && setGot({ turns: [], failed: true, reason: `The transcript could not be loaded (${err.message}).` }));
    return () => { on = false; };
  }, [open, got, again, call.consultation_id]);
  return (
    <details className="border-t border-slate-100 pt-3" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="text-sm font-semibold cursor-pointer">Transcript</summary>
      {!got ? <p role="status" className="mt-2 text-sm text-slate-600 flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" />Loading from Sarvam…</p>
        : got.turns.length ? (
          <ul className="mt-2 space-y-2">{got.turns.map((t, i) => <li key={i} className="text-sm break-words"><span className="block text-xs text-slate-500">{t.speaker}</span>{t.text}</li>)}</ul>
        ) : (
          <p role="status" className="mt-2 text-sm text-slate-600">{got.reason} {got.failed && <button type="button" onClick={() => { setGot(null); setAgain(again + 1); }} className="font-semibold text-trust-navy underline cursor-pointer">Try again</button>}</p>
        )}
    </details>
  );
};

const Review = ({ call, onDone }) => {
  const [answer, setAnswer] = useState('');
  const [note, setNote] = useState('');
  const [name, setName] = useState(call.agronomist || getAdminUser());
  const [state, setState] = useState({ busy: false, error: '' });
  if (call.review === 'reviewed') {
    return (
      <div className="text-sm text-slate-800 space-y-1">
        {call.review_answer && <p className="whitespace-pre-wrap">{call.review_answer}</p>}
        {call.review_note && <p>{call.review_note}</p>}
        <p className="text-slate-500">{call.reviewed_by}, {callTime(call.reviewed_at)}{call.farmer_told ? `. Message to the farmer: ${call.farmer_told}` : ''}</p>
      </div>
    );
  }
  const send = async (fields) => {
    setState({ busy: true, error: '' });
    try {
      onDone(await reviewConsultation(call.consultation_id, { agronomist: name, ...fields }));
    } catch (err) {
      setState({ busy: false, error: err.message });
    }
  };
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600">
        Waiting for {call.agronomist || 'an agronomist. This farmer has none yet: choose one in Farmer Directory'}.{' '}
        {call.team_told ? `An email goes to ${call.team_told} ${call.team_told === 1 ? 'person' : 'people'} on the escalation list.` : 'No email went out: escalation emails are off in Settings, or nobody is on the list.'}
      </p>
      <label className="block text-xs font-semibold text-slate-600 space-y-1"><span>Answer for the farmer</span>
        <textarea rows={4} maxLength={2000} value={answer} onChange={(e) => setAnswer(e.target.value)} className={field} /></label>
      <label className="block text-xs font-semibold text-slate-600 space-y-1"><span>Agronomist who gives this answer</span>
        <input maxLength={60} value={name} onChange={(e) => setName(e.target.value)} className={field} /></label>
      <button type="button" disabled={state.busy || !answer.trim() || !name.trim()} onClick={() => send({ action: 'answer', answer })} className={primary}>Send answer</button>
      <label className="block text-xs font-semibold text-slate-600 space-y-1 pt-3 border-t border-slate-100"><span>Or, if the farmer was already told, what was done</span>
        <input maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} className={field} /></label>
      <button type="button" disabled={state.busy || !note.trim()} onClick={() => send({ action: 'done', note })} className={plain}>Mark as done</button>
      {state.error && <p role="alert" className="text-sm font-semibold text-rose-700">{state.error}</p>}
    </div>
  );
};

/** One consultation call: what was asked and said, the agronomist's answer, the recording, the transcript and the cost. */
export const ConsultationDrawer = ({ id, onClose, onChanged }) => {
  const ref = useRef(null);
  const [call, setCall] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    if (!ref.current.open) ref.current.showModal();     // the browser keeps the focus inside and closes on Escape
  }, []);
  useEffect(() => {
    let on = true;
    getConsultation(id).then((c) => on && setCall(c)).catch((err) => on && setError(err.message));
    return () => { on = false; };
  }, [id]);
  const facts = call && [
    ['Counted in the plan', call.counted ? `Yes, once${call.plan ? ` (${call.plan})` : ''}` : 'No'],
    ['Length', call.duration_s ? `${Math.floor(call.duration_s / 60)}m ${call.duration_s % 60}s` : 'Not known yet'],
    ['Tokens', `${call.tokens.input} in, ${call.tokens.output} out`],
    ['Gemini', rupees(call.cost.gemini_inr)], ['Phone call', rupees(call.cost.call_inr)], ['Estimated total', rupees(call.cost.total_inr)],
  ];
  return (
    <dialog ref={ref} onClose={onClose} onClick={(e) => e.target === ref.current && onClose()} aria-label="Consultation call"
      className="!m-0 !ml-auto w-full max-w-xl h-dvh max-h-none p-0 bg-trust-canvas text-slate-900 overflow-y-auto overscroll-contain backdrop:bg-slate-900/40">
      <header className="sticky top-0 z-10 bg-white border-b border-slate-200 px-4 sm:px-5 py-3 flex items-start gap-3">
        <div className="min-w-0 flex-1 space-y-1">
          <h2 className="text-base font-bold truncate">{call ? call.farmer_name || 'No name' : error ? 'This call could not be opened' : 'Loading…'}</h2>
          {call && <p className="text-xs text-slate-500">{callTime(call.created_at)}, {LANGUAGES[call.language] || call.language}</p>}
          {call && <p className="flex flex-wrap gap-1.5"><Pill {...(RESULT[call.status] || RESULT.working)} />{call.review && <Pill {...REVIEW[call.review]} />}{call.simulated && <Pill text="Simulated" tone="slate" />}</p>}
        </div>
        <button type="button" onClick={onClose} aria-label="Close" className="p-2 rounded-lg text-slate-500 hover:bg-slate-100 cursor-pointer"><X className="w-5 h-5" /></button>
      </header>
      <div className="p-4 sm:p-5 space-y-4">
        {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
        {call && (
          <>
            <Section title="Question and answer">
              {call.asked.map((a) => (
                <div key={a.at + a.question} className={`border-l-[3px] pl-3 space-y-1.5 break-words ${a.status === 'answered' ? 'border-emerald-500' : ['agronomist', 'failed'].includes(a.status) ? 'border-amber-400' : 'border-slate-300'}`}>
                  <p className="text-sm font-bold">{a.question}</p>
                  <p className="text-sm">{a.said || 'Being answered…'}</p>
                  {a.reason && <p className="text-xs text-slate-500">Why it went to the agronomist: {a.reason}</p>}
                  {a.draft && <p className="text-xs bg-amber-50 border border-amber-200 rounded-lg p-2"><strong>Gemini’s draft, not told to the farmer:</strong> {a.draft}</p>}
                </div>
              ))}
            </Section>
            {call.review && <Section title="Agronomist"><Review key={call.review} call={call} onDone={(c) => { setCall({ ...c, can_download: call.can_download }); onChanged(); }} /></Section>}
            {call.summary && <Section title="Summary"><p className="text-sm">{call.summary}</p></Section>}
            <Section title="Call">
              <Recording call={call} />
              <Transcript call={call} />
              <details className="border-t border-slate-100 pt-3">
                <summary className="text-sm font-semibold cursor-pointer">Use and cost</summary>
                <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">{facts.map(([k, v]) => <React.Fragment key={k}><dt className="text-slate-500">{k}</dt><dd>{v}</dd></React.Fragment>)}</dl>
              </details>
            </Section>
          </>
        )}
      </div>
    </dialog>
  );
};
