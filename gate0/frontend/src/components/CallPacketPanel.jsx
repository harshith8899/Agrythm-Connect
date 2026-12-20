import React from 'react';

// ACK-79: the details a visit acknowledgement or advisory call was based on (the "call details packet"), read once
// before the call and saved with it. Shown only for those calls; it never holds a phone number.
const yesNo = (v) => (v ? 'Yes' : 'No');

export default function CallPacketPanel({ packet }) {
  if (!packet) return null;
  const rows = [
    ['Read from', packet.source === 'trust_ai' ? 'Trust AI' : 'Agrythm Connect farmer tables'],
    ['Consent', yesNo(packet.consent)],
    ['Active', yesNo(packet.active)],
    ['Phone on file', yesNo(packet.phone_on_file)],
    ['Place', packet.place || 'Not recorded'],
    ['Crop', packet.crop ? `${packet.crop} (cycle ${packet.cycle_id || '?'})` : 'Not recorded'],
    ['Agronomist', packet.agronomist],
    ...(packet.call_type === 'fpo_ready'
      ? [['Advisory', `${packet.prescription_id || '?'} (${packet.prescription_status || 'unknown'})`],
         ['Bill', packet.bill_amount ? `₹${packet.bill_amount}` : 'Not given'],
         ['Products', packet.fulfilment || 'Not given']]
      : packet.call_type === 'prescription'
      ? [['Advisory', `${packet.prescription_id || '?'} (${packet.prescription_status || 'unknown'})`]]
      : [['Visit', `${packet.visit_date || 'date missing'}${packet.visit_id ? ` · ${packet.visit_id}` : ''}`],
         ['Observations', packet.observations || 'None recorded yet (no call without them)']]),
  ];
  const script = packet.script;
  const recent = Array.isArray(packet.recent_calls) ? packet.recent_calls : [];
  return (
    <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200/80">
      <span className="text-[10px] font-bold tracking-wider text-slate-400 uppercase">
        Call details used{packet.one_way ? ' · one-way call' : ''}{packet.is_demo ? ' · demo farmer' : ''}
      </span>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 mt-2 text-xs">
        {rows.map(([k, v]) => (
          <React.Fragment key={k}>
            <dt className="text-slate-500">{k}</dt>
            <dd className="font-semibold text-slate-800">{v}</dd>
          </React.Fragment>
        ))}
      </dl>
      {script?.error && (
        <p className="mt-3 text-xs text-amber-800">
          The point-by-point script could not be written ({script.error}). The agent summed up the observations instead.
        </p>
      )}
      {script?.text && (
        <div className="mt-3 text-xs">
          <span className="text-slate-500">Script read to the farmer</span>
          <p className="mt-1 whitespace-pre-line leading-relaxed text-slate-800">{script.text_en || script.text}</p>
          {script.text_en && script.text_en !== script.text && (
            <details className="mt-2">
              <summary className="cursor-pointer font-semibold text-slate-600">In the farmer's language</summary>
              <p className="mt-1 whitespace-pre-line leading-relaxed text-slate-800">{script.text}</p>
            </details>
          )}
        </div>
      )}
      <div className="mt-3 text-xs">
        <span className="text-slate-500">Last {recent.length || ''} calls: </span>
        {recent.length === 0 ? (
          <span className="text-slate-700">none before this one</span>
        ) : (
          <ul className="mt-1 space-y-0.5">
            {recent.map((c, i) => (
              <li key={i} className="text-slate-700">
                <span className="font-mono text-slate-500">{(c.when || '').replace('T', ' ')}</span> · {c.kind} ·{' '}
                <span className="font-semibold">{c.outcome || 'no result'}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
