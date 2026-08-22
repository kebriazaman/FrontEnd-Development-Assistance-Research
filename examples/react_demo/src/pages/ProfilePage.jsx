import ProfileHeader from "../components/ProfileHeader";
import { useProfile } from "../hooks/useProfile";

export default function ProfilePage() {
  const profile = useProfile();

  return <ProfileHeader profile={profile} />;
}
