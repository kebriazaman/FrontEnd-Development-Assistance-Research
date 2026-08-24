export async function getProfile() {
  const response = await fetch('http://127.0.0.1:8000/api/profile');
  if (!response.ok) throw new Error(`Profile request failed: ${response.status}`);
  return response.json();
}
