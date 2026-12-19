import { useCallback, useEffect, useState } from 'react';
import { getAgronomists, getFpos } from '../utils';

const read = async () => {
  const [a, f] = await Promise.all([getAgronomists().catch(() => null), getFpos().catch(() => null)]);
  return { agronomist: a?.agronomists || null, fpo: f?.fpos || null, loaded: true };
};

/** The agronomists and FPOs kept in Trust AI (user, 19 Dec 2026): { people: { agronomist, fpo, loaded }, reload }.
 *  A list is null when Trust AI gives none (the real one, or switched off). */
export const usePeople = () => {
  const [people, setPeople] = useState({ agronomist: null, fpo: null, loaded: false });
  const reload = useCallback(async () => setPeople(await read()), []);
  useEffect(() => {
    let on = true;
    read().then((p) => { if (on) setPeople(p); });
    return () => { on = false; };
  }, []);
  return { people, reload };
};
