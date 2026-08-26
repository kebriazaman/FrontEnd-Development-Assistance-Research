import { useCallback, useEffect, useState } from 'react';
import { getProfile, triggerSchemaChange } from '../api/profileApi.js';

export function useProfile() {
  const [profile, setProfile] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  const reload = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getProfile();
      setProfile(data);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    getProfile()
      .then((data) => { if (active) setProfile(data); })
      .catch((err) => { if (active) setError(err); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const onEditProfile = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      await triggerSchemaChange();
      const data = await getProfile();
      setProfile(data);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }, []);

  return { profile, loading, error, busy, reload, onEditProfile };
}
