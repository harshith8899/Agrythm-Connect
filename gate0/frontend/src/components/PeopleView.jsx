import React, { useState } from 'react';
import { Plus, Store, Trash2, UserCog } from 'lucide-react';
import { addAgronomist, addFpo, confirmDialog, deleteAgronomist, deleteFpo, getAdminRole, reassignFarmers, setFarmersFpo } from '../utils';
import { usePeople } from '../hooks/usePeople';

// Agronomists and FPOs: added, deleted and changed in one place, shared with Trust AI (user, 19 Dec 2026)
const isAdmin = () => (getAdminRole() || 'ops_manager') === 'ops_manager';
const count = (n) => `${n} farmer${n === 1 ? '' : 's'}`;
const NO_FPO = '__none__';

const KINDS = {
  agronomist: {
    title: 'Agronomists', one: 'agronomist', label: 'Agronomist', icon: UserCog, does: 'looks after', none: 'Nobody yet',
    text: 'The farmer hears the agronomist’s name on the call.',
    add: addAgronomist, remove: deleteAgronomist, give: (id, name) => reassignFarmers([id], name),
    moves: (to) => `Open cases and bills waiting for review go to ${to} too.`,
  },
  fpo: {
    title: 'FPOs', one: 'FPO', label: 'FPO', icon: Store, does: 'serves', none: 'No FPO',
    text: 'The FPO gets the products ready and uploads the bill. A farmer can also have no FPO.',
    add: addFpo, remove: deleteFpo, give: (id, name) => setFarmersFpo([id], name),
    moves: (to) => (to ? `Unfinished bills go to ${to} too.` : 'The farmer is then called without waiting for an FPO’s bill.'),
  },
};

const inputCls = 'h-10 px-3 w-full bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:outline-hidden focus:bg-white focus:border-trust-navy';

const PeopleCard = ({ kind, list, onChanged }) => {
  const k = KINDS[kind];
  const Icon = k.icon;
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState(null);             // { ok, text }

  const run = async (work, done) => {
    setBusy(true);
    setNote(null);
    try {
      const out = await work();
      await onChanged();
      setNote({ ok: true, text: done(out) });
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
    if (await run(() => k.add(name, email), (o) => `${o.added} added.`)) {
      setName('');
      setEmail('');
    }
  };

  const onDelete = async (p) => {
    const others = list.filter((x) => x.name !== p.name);
    if (p.farmers && !others.length && kind !== 'fpo') {
      setNote({ ok: false, text: `${p.name} ${k.does} ${count(p.farmers)}. Add another ${k.one} first, who can take them over.` });
      return;
    }
    const choices = [
      ...others.map((x) => ({ value: x.name, label: x.name, description: `Now ${count(x.farmers)}` })),
      ...(kind === 'fpo' ? [{ value: NO_FPO, label: 'No FPO', description: 'These farmers are called without waiting for an FPO’s bill' }] : []),
    ];
    const answer = await confirmDialog({
      title: `Delete ${p.name}?`,
      message: p.farmers
        ? `${p.name} ${k.does} ${count(p.farmers)}. Who takes them over? What is already recorded keeps the name.`
        : `${p.name} has no farmers. What is already recorded keeps the name.`,
      confirmLabel: `Delete ${k.one}`,
      cancelLabel: 'Keep',
      tone: 'danger',
      ...(p.farmers ? { choices } : {}),
    });
    if (!answer) return;
    const to = p.farmers && answer !== NO_FPO ? answer : '';
    await run(() => k.remove(p.name, to), (o) => `${o.deleted} deleted${o.moved ? `, ${count(o.moved)} moved to ${to || 'no FPO'}` : ''}.`);
  };

  return (
    <section className="bg-white rounded-2xl border border-slate-200/80 p-5 space-y-4" aria-label={k.title}>
      <div>
        <h2 className="text-base font-bold text-slate-900 inline-flex items-center gap-2"><Icon className="w-4 h-4 text-trust-navy" />{k.title}</h2>
        <p className="text-sm text-slate-500 mt-0.5">{k.text}</p>
      </div>
      {isAdmin() && (
        <form onSubmit={onAdd} className="flex flex-col sm:flex-row gap-2">
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} placeholder={`New ${k.one}’s name`} aria-label={`New ${k.one}’s name`} className={inputCls} />
          {kind === 'fpo' && (
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} maxLength={120} placeholder="Email (optional)" aria-label="New FPO’s email, optional" className={inputCls} />
          )}
          <button type="submit" disabled={busy || !name.trim()} className="h-10 px-4 rounded-xl inline-flex items-center justify-center gap-1.5 whitespace-nowrap bg-trust-navy text-white text-sm font-semibold hover:bg-slate-800 disabled:opacity-50 cursor-pointer">
            <Plus className="w-4 h-4" />Add {k.one}
          </button>
        </form>
      )}
      {note && <p role="status" className={`text-sm font-semibold ${note.ok ? 'text-trust-green' : 'text-rose-700'}`}>{note.text}</p>}
      {list.length === 0
        ? <p className="text-sm text-slate-500">None yet. Add the first one above.</p>
        : (
          <ul className="divide-y divide-slate-100">
            {list.map((p) => (
              <li key={p.name} className="flex items-center gap-3 py-2.5 text-sm">
                <span className="min-w-0 flex-1">
                  <span className="font-semibold text-slate-900 block truncate">{p.name}</span>
                  {p.email && <span className="text-xs text-slate-500 block truncate">{p.email}</span>}
                </span>
                <span className="text-slate-500 whitespace-nowrap">{count(p.farmers)}</span>
                {isAdmin() && (
                  <button type="button" onClick={() => onDelete(p)} disabled={busy} aria-label={`Delete ${p.name}`} className="h-9 px-3 rounded-xl inline-flex items-center gap-1.5 bg-white border border-rose-200 text-rose-700 hover:bg-rose-50 text-xs font-semibold disabled:opacity-50 cursor-pointer">
                    <Trash2 className="w-3.5 h-3.5" />Delete
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
    </section>
  );
};

export const PeopleView = ({ onChanged }) => {
  const { people, reload } = usePeople();
  const changed = async () => {
    await reload();
    if (onChanged) onChanged();
  };
  if (!people.loaded) return <p className="text-sm text-slate-500">Loading…</p>;
  if (!people.agronomist && !people.fpo) {
    return <p className="text-sm text-slate-600">The agronomists and FPOs could not be read from Trust AI. Reload the page in a minute.</p>;
  }
  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600">Mock Trust AI uses the same lists. To change who looks after one farmer, open Farmer Directory and choose another name on the farmer&apos;s card.</p>
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 items-start">
        {people.agronomist && <PeopleCard kind="agronomist" list={people.agronomist} onChanged={changed} />}
        {people.fpo && <PeopleCard kind="fpo" list={people.fpo} onChanged={changed} />}
      </div>
    </div>
  );
};

/** On a Trust AI farmer's card: the agronomist or FPO, and another one to choose. */
export const FarmerPerson = ({ kind, farmer, list, onChanged }) => {
  const k = KINDS[kind];
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const now = farmer[kind] || '';
  if (!list || !isAdmin()) {
    return <p className="text-[11px] text-slate-500">{k.label}: <strong className="text-slate-700">{now || k.none}</strong></p>;
  }
  const onPick = async (e) => {
    const to = e.target.value;
    if (to === now) return;
    const sure = await confirmDialog({
      title: to ? `${k.label} of ${farmer.farmer_name || 'this farmer'}: ${to}?` : `No FPO for ${farmer.farmer_name || 'this farmer'}?`,
      message: `${now ? `Now ${now}. ` : ''}${k.moves(to)}`,
      confirmLabel: `Change ${k.one}`,
    });
    if (!sure) return;
    setBusy(true);
    setError('');
    try {
      await k.give(farmer.farmer_id, to);
      if (onChanged) await onChanged();
    } catch (err) {
      setError(err.message || `Could not change the ${k.one}`);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div>
      <label className="flex items-center gap-2 text-[11px] text-slate-500">
        <span className="w-16 shrink-0">{k.label}:</span>
        <select value={now} onChange={onPick} disabled={busy} className="h-7 px-2 min-w-0 flex-1 bg-slate-50 border border-slate-200 rounded-lg text-[11px] font-semibold text-slate-700 cursor-pointer disabled:opacity-50">
          {(kind === 'fpo' || !now) && <option value="">{kind === 'fpo' ? 'No FPO' : 'Nobody yet: choose'}</option>}
          {now && !list.some((p) => p.name === now) && <option value={now}>{now}</option>}
          {list.map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}
        </select>
      </label>
      {error && <p role="alert" className="text-[11px] font-semibold text-rose-700 mt-1">{error}</p>}
    </div>
  );
};
