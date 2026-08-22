export default function ProfileHeader({ profile }) {
  if (!profile) return null;

  return (
    <header>
      <h1>{profile.customerName}</h1>
      <p>{profile.email}</p>
    </header>
  );
}
