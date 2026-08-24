import { useEffect, useState } from 'react';
import { getProfile } from '../api/profileApi.js';

export function useProfile() {
  const [profile, setProfile] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  useEffect(() => {
    let active = true;
    getProfile()
      .then((data) => { if (active) setProfile(data); })
      .catch((err) => { if (active) setError(err); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);
  return { profile, loading, error };
}
