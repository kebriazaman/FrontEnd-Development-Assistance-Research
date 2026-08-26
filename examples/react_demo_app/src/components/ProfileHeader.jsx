export default function ProfileHeader({ profile, busy = false, onEditProfile }) {
  return (
    <section className="card" data-testid="profile-card">
      <h1 data-testid="customer-name">{profile.customerName ?? profile.fullName}</h1>
      <p data-testid="customer-email">{profile.email}</p>
      <button type="button" disabled={busy} onClick={onEditProfile}>
        {busy ? 'Updating API…' : 'Edit Profile'}
      </button>
      <p style={{ fontSize: '0.85rem', opacity: 0.75 }}>
        Click Edit Profile to switch the API schema (v1 ↔ v2). FDA monitor should detect the change.
      </p>
    </section>
  );
}
