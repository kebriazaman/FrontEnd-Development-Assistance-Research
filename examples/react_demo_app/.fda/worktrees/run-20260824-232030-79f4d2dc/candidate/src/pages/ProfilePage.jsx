import ProfileHeader from '../components/ProfileHeader.jsx';
import { useProfile } from '../hooks/useProfile.js';

export default function ProfilePage() {
  const { profile, loading, error } = useProfile();
  if (loading) return <main><p role="status">Loading profile…</p></main>;
  if (error) return <main><p role="alert">Unable to load profile.</p></main>;
  if (!profile || Object.keys(profile).length === 0) return <main><p data-testid="empty-state">No profile data.</p></main>;
  return <main><ProfileHeader profile={profile} /></main>;
}
