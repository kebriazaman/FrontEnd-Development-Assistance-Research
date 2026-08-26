import ProfileHeader from '../components/ProfileHeader.jsx';
import { useProfile } from '../hooks/useProfile.js';

export default function ProfilePage() {
  const { profile, loading, error, busy, onEditProfile, reload } = useProfile();
  if (loading) return <main><p role="status">Loading profile…</p></main>;
  if (error) {
    return (
      <main>
        <p role="alert">Unable to load profile.</p>
        <p style={{ fontSize: '0.9rem' }}>
          Make sure the mock API is running: <code>python .\mock_api.py</code> in <code>examples\react_demo_app</code>.
        </p>
        <p style={{ fontSize: '0.85rem', opacity: 0.8 }}>{String(error?.message || error)}</p>
        <button type="button" onClick={reload}>Retry</button>
      </main>
    );
  }
  if (!profile || Object.keys(profile).length === 0) return <main><p data-testid="empty-state">No profile data.</p></main>;
  return (
    <main>
      <ProfileHeader profile={profile} busy={busy} onEditProfile={onEditProfile} />
    </main>
  );
}
