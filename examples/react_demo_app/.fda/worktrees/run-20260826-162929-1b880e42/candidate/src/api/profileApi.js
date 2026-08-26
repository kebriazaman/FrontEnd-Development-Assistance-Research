/** Call mock API on :8000 directly so FDA mitmproxy can observe GET /api/profile. */
const API_BASE = 'http://127.0.0.1:8000';

export async function getProfile() {
  const response = await fetch(`${API_BASE}/api/profile`);
  if (!response.ok) throw new Error(`Profile request failed: ${response.status}`);
  return response.json();
}

/** Flip mock API schema (v1 ↔ v2). Next getProfile() returns the new shape for FDA to detect. */
export async function triggerSchemaChange() {
  const response = await fetch(`${API_BASE}/api/trigger-schema-change`, {
    method: 'POST',
  });
  if (!response.ok) throw new Error(`Schema trigger failed: ${response.status}`);
  return response.json();
}
