import { useCallback, useEffect, useState } from 'react';
import { getAgronomists } from '../utils';

/** The agronomists kept in Trust AI (user, 19 Dec 2026): { list, reload }. list is null when Trust AI gives none. */
export const useAgronomists = () => {
  const [list, setList] = useState(null);
  const reload = useCallback(async () => {
    try {
      setList((await getAgronomists()).agronomists || []);
    } catch {
      setList(null);                                  // the real Trust AI, or switched off: nothing to manage here
    }
  }, []);
  useEffect(() => {
    let on = true;
    getAgronomists().then((r) => { if (on) setList(r.agronomists || []); }).catch(() => { if (on) setList(null); });
    return () => { on = false; };
  }, []);
  return { list, reload };
};
