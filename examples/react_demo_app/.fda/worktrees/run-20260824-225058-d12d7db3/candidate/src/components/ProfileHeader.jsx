export default function ProfileHeader({ profile }) {
  return (
    <section className="card" data-testid="profile-card">
      <h1 data-testid="customer-name">{profile.customerName}</h1>
      <p data-testid="customer-email">{profile.email}</p>
      <button type="button">Edit Profile</button>
    </section>
  );
}
