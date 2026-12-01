const API_BASE = '/api/v1';

export function getPatientToken(): string | null {
  return localStorage.getItem('cf_patient_token');
}

export async function patientFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getPatientToken();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options.headers as Record<string, string>),
  };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (res.status === 401) {
    localStorage.removeItem('cf_patient_token');
    localStorage.removeItem('cf_patient_name');
    if (window.location.pathname !== '/enroll') {
      window.location.href = '/enroll';
    }
    throw new Error('Сессия истекла, выполните повторный вход');
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Ошибка запроса' }));
    throw new Error(err.detail || 'Ошибка запроса');
  }
  return res.json();
}
