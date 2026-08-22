import { useEffect, useState } from "react";
import { getProfile } from "../api/profileApi";

export function useProfile() {
  const [profile, setProfile] = useState(null);

  useEffect(() => {
    getProfile().then(setProfile);
  }, []);

  return profile;
}
