import React, { useState } from 'react';
import { XCircle } from 'lucide-react';
import { cancelQueuedCall, confirmDialog } from '../utils';

// A call waiting in the queue (In Queue or Retrying) can be cancelled before it is placed (user, 7 Dec 2026).
// A call already on the phone is not stopped. Booked callbacks have their own cancel (ACK-76).
const WAITING = ['In Queue', 'Retrying'];

export default function CancelQueuedCall({ call }) {
  const [state, setState] = useState({ busy: false, done: '', error: '' });
  if (!call || !WAITING.includes(call.status)) return null;
  const baseId = String(call.call_id || '').replace(/ \(Attempt \d+\)$/, '');

  const onCancel = async () => {
    const ok = await confirmDialog({
      title: 'Cancel this waiting call?',
      message: `${call.farmer_name || 'This farmer'} will not be called for this ${call.status === 'Retrying' ? 'retry' : 'call'}. A call already on the phone is not stopped.`,
      confirmLabel: 'Cancel the call',
      cancelLabel: 'Keep it',
      tone: 'danger',
    });
    if (!ok) return;
    setState({ busy: true, done: '', error: '' });
    try {
      await cancelQueuedCall(baseId, 'cancelled from the call details');
      setState({ busy: false, done: 'Cancelled. The list updates in a few seconds.', error: '' });
    } catch (e) {
      setState({ busy: false, done: '', error: e.message || 'Could not cancel' });
    }
  };

  return (
    <div className="p-4 rounded-2xl bg-amber-50 border border-amber-200 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
      <div className="text-xs text-amber-900">
        <span className="font-bold">Waiting in the queue.</span>{' '}
        {call.next_attempt_at ? `Next try: ${call.next_attempt_at}.` : 'Not placed yet.'}
        {state.done && <div className="mt-1 font-semibold text-emerald-700">{state.done}</div>}
        {state.error && <div className="mt-1 font-semibold text-rose-700">{state.error}</div>}
      </div>
      {!state.done && (
        <button
          onClick={onCancel}
          disabled={state.busy}
          className="h-8 px-3 rounded-xl inline-flex items-center gap-1.5 bg-white border border-rose-200 text-rose-700 hover:bg-rose-50 text-xs font-semibold disabled:opacity-50 cursor-pointer"
        >
          <XCircle className="w-3.5 h-3.5" />
          {state.busy ? 'Cancelling...' : 'Cancel this call'}
        </button>
      )}
    </div>
  );
}
