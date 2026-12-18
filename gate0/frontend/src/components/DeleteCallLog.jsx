import React, { useState } from 'react';
import { Trash2 } from 'lucide-react';
import { askAndDeleteCallLogs, getAdminRole } from '../utils';

// Deletes one call's log from its details (user, 18 Dec 2026). A call still waiting or on the phone is cancelled first.
const BUSY = ['In Queue', 'In Call', 'Retrying', 'Callback Scheduled'];

export default function DeleteCallLog({ call, onDeleted }) {
  const [state, setState] = useState({ busy: false, error: '' });
  if (!call || BUSY.includes(call.status) || (getAdminRole() || 'ops_manager') !== 'ops_manager') return null;
  const onDelete = async () => {
    setState({ busy: true, error: '' });
    try {
      const out = await askAndDeleteCallLogs([String(call.call_id || '').replace(/ \(Attempt \d+\)$/, '')]);
      setState({ busy: false, error: out?.message || '' });
      if (out?.deleted) onDeleted?.();
    } catch (e) {
      setState({ busy: false, error: e.message || 'Could not delete' });
    }
  };
  return (
    <div className="flex flex-col items-end gap-1">
      <button
        type="button"
        onClick={onDelete}
        disabled={state.busy}
        className="h-8 px-3 rounded-xl inline-flex items-center gap-1.5 bg-white border border-rose-200 text-rose-700 hover:bg-rose-50 text-xs font-semibold disabled:opacity-50 cursor-pointer"
      >
        <Trash2 className="w-3.5 h-3.5" />
        {state.busy ? 'Deleting...' : 'Delete this call log'}
      </button>
      {state.error && <div className="text-xs font-semibold text-rose-700" role="alert">{state.error}</div>}
    </div>
  );
}
