import React, { useState } from 'react';
import { Plus, Trash2, UserCog } from 'lucide-react';
import { addAgronomist, confirmDialog, deleteAgronomist, getAdminRole, reassignFarmers } from '../utils';

const isAdmin = () => (getAdminRole() || 'ops_manager') === 'ops_manager';
const count = (n) => `${n} farmer${n === 1 ? '' : 's'}`;

/** Adds and deletes agronomists. Deleting one with farmers asks who takes them over. */
export const AgronomistsPanel = ({ list, onChanged }) => {
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState(null);             // { ok, text }
  if (!list || !isAdmin()) return null;

  const run = async (work, done) => {
    setBusy(true);
    setNote(null);
    try {
      const out = await work();
      setNote({ ok: true, text: done(out) });
      await onChanged();
      return true;
    } catch (err) {
      setNote({ ok: false, text: err.message || 'That did not work' });
      return false;
    } finally {
      setBusy(false);
    }
  };

  const onAdd = async (e) => {
    e.preventDefault();
    if (await run(() => addAgronomist(name), (o) => `${o.added} added.`)) setName('');
  };

  const onDelete = async (a) => {
    const others = list.filter((x) => x.name !== a.name);
    if (a.farmers && !others.length) {
      setNote({ ok: false, text: `${a.name} looks after ${count(a.farmers)}. Add another agronomist first, who can take them over.` });
      return;
    }
    const answer = await confirmDialog({
      title: `Delete ${a.name}?`,
      message: a.farmers
        ? `${a.name} looks after ${count(a.farmers)}. Who takes them over? Past visits and advisories keep ${a.name}'s name.`
        : `${a.name} has no farmers. Past visits and advisories keep the name.`,
      confirmLabel: 'Delete agronomist',
      cancelLabel: 'Keep',
      tone: 'danger',
      ...(a.farmers ? { choices: others.map((x) => ({ value: x.name, label: x.name, description: `Now ${count(x.farmers)}` })) } : {}),
    });
    if (!answer) return;
    await run(() => deleteAgronomist(a.name, a.farmers ? answer : ''),
      (o) => `${o.deleted} deleted${o.moved ? `, ${count(o.moved)} moved to ${answer}` : ''}.`);
  };

  return (
    <section className="bg-white rounded-2xl border border-slate-200/80 p-5 space-y-4 text-left" aria-label="Agronomists">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-bold text-slate-900 inline-flex items-center gap-2"><UserCog className="w-4 h-4 text-trust-navy" />Agronomists ({list.length})</h3>
          <p className="text-xs text-slate-500 mt-0.5">Shared with Trust AI. The farmer hears the agronomist&apos;s name on the call.</p>
        </div>
        <form onSubmit={onAdd} className="flex gap-2">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={60}
            placeholder="New agronomist's name"
            aria-label="New agronomist's name"
            className="h-9 px-3 w-full sm:w-56 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-900 focus:outline-hidden focus:bg-white focus:border-trust-navy"
          />
          <button type="submit" disabled={busy || !name.trim()} className="h-9 px-3.5 rounded-xl inline-flex items-center gap-1.5 whitespace-nowrap bg-trust-navy text-white text-xs font-semibold hover:bg-slate-800 disabled:opacity-50 cursor-pointer">
            <Plus className="w-3.5 h-3.5" />Add
          </button>
        </form>
      </div>
      {list.length === 0
        ? <p className="text-xs text-slate-500">No agronomists yet. Add the first one above.</p>
        : (
          <ul className="flex flex-wrap gap-2">
            {list.map((a) => (
              <li key={a.name} className="inline-flex items-center gap-2 pl-3 pr-1 py-1 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-800">
                <span className="font-semibold">{a.name}</span>
                <span className="text-slate-500">{count(a.farmers)}</span>
                <button type="button" onClick={() => onDelete(a)} disabled={busy} title={`Delete ${a.name}`} aria-label={`Delete ${a.name}`} className="h-7 w-7 rounded-lg inline-flex items-center justify-center text-slate-500 hover:bg-rose-50 hover:text-rose-700 disabled:opacity-50 cursor-pointer">
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </li>
            ))}
          </ul>
        )}
      {note && <p role="status" className={`text-xs font-semibold ${note.ok ? 'text-trust-green' : 'text-rose-700'}`}>{note.text}</p>}
    </section>
  );
};

/** On a Trust AI farmer's card: who looks after them, and another one to choose. */
export const FarmerAgronomist = ({ farmer, list, onChanged }) => {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const now = farmer.agronomist || '';
  if (!list || !isAdmin()) {
    return <p className="text-[11px] text-slate-500">Agronomist: <strong className="text-slate-700">{now || 'Nobody yet'}</strong></p>;
  }
  const onPick = async (e) => {
    const to = e.target.value;
    if (!to || to === now) return;
    const sure = await confirmDialog({
      title: `Give ${farmer.farmer_name || 'this farmer'} to ${to}?`,
      message: `${now ? `Now with ${now}. ` : ''}Open cases and bills waiting for review go to ${to} too.`,
      confirmLabel: 'Change agronomist',
    });
    if (!sure) return;
    setBusy(true);
    setError('');
    try {
      await reassignFarmers([farmer.farmer_id], to);
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not change the agronomist');
    } finally {
      setBusy(false);
    }
  };
  return (
    <div>
      <label className="flex items-center gap-2 text-[11px] text-slate-500">
        Agronomist:
        <select value={now} onChange={onPick} disabled={busy} className="h-7 px-2 min-w-0 flex-1 bg-slate-50 border border-slate-200 rounded-lg text-[11px] font-semibold text-slate-700 cursor-pointer disabled:opacity-50">
          {!now && <option value="">Nobody yet: choose</option>}
          {now && !list.some((a) => a.name === now) && <option value={now}>{now}</option>}
          {list.map((a) => <option key={a.name} value={a.name}>{a.name}</option>)}
        </select>
      </label>
      {error && <p role="alert" className="text-[11px] font-semibold text-rose-700 mt-1">{error}</p>}
    </div>
  );
};
