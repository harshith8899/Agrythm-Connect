import React, { useState } from 'react';
import { XCircle } from 'lucide-react';
import { cancelAllQueued, confirmDialog } from '../utils';

// Header button: cancel every call waiting in the queue (user, 7 Dec 2026): weather retries, farmers not yet called in
// a send that is running, and visit or advisory calls that are retrying or held. Calls on the phone and booked
// callbacks are left alone.
export default function CancelQueueButton({ disabled = false }) {
  const [label, setLabel] = useState('');
  const onClick = async () => {
    const ok = await confirmDialog({
      title: 'Cancel every waiting call?',
      message: 'Retries still to come, farmers not yet called in a send that is running, and waiting visit or advisory calls are cancelled. Calls already on the phone and booked callbacks are not touched.',
      confirmLabel: 'Cancel the queue',
      cancelLabel: 'Keep the queue',
      tone: 'danger',
    });
    if (!ok) return;
    try {
      const res = await cancelAllQueued('cancel queue button');
      setLabel(res && res.cancelled ? `Cancelled ${res.cancelled}` : 'Nothing waiting');
    } catch (e) {
      setLabel('Cancel failed');
    }
    setTimeout(() => setLabel(''), 4000);
  };
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      title="Cancel every call waiting in the queue (calls on the phone are not stopped)"
      className="h-9 px-3.5 rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1.5 bg-white border border-rose-200 text-rose-700 hover:bg-rose-50 text-xs font-semibold transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
    >
      <XCircle className="w-3.5 h-3.5" />
      <span>{label || 'Cancel queue'}</span>
    </button>
  );
}
