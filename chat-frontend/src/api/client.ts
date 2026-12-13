import axios from 'axios';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { useAuthStore } from '../stores/authStore';
import { formatApiErrorMessage } from '../utils/formatApiErrorMessage';

const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_URL || 'http://localhost:8000',
  headers: { 'Content-Type': 'application/json' },
});

apiClient.interceptors.request.use((config) => {
  const token = localStorage.getItem(AUTH_TOKEN_KEY);
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

function signInAgain(): void {
  useAuthStore.getState().clearSession();
  window.location.replace('/signin');
}

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      signInAgain();
      return Promise.reject(new Error('Session expired. Redirecting to sign in.'));
    }
    const formatted = formatApiErrorMessage(error.response?.data);
    const message =
      formatted ||
      error.message ||
      'An unexpected error occurred';
    return Promise.reject(Object.assign(new Error(message), {
      status: error.response?.status,
      code: error.response?.data?.code ?? error.code,
      question: error.response?.data?.question,
    }));
  }
);

export function getAuthHeaders(): Record<string, string> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  const token = localStorage.getItem(AUTH_TOKEN_KEY);
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  return headers;
}

/**
 * The server's sentence for a refused `fetch`, with its status, code and open question, or the fallback.
 * An expired sign-in leads to the sign-in page, as it does for each other request.
 */
export async function refusal(
  response: Response,
  fallback: string,
): Promise<Error & { status: number; code?: string; question?: object }> {
  if (response.status === 401) signInAgain();
  const body = await response.json().catch(() => null);
  const message = formatApiErrorMessage(body) ?? `${fallback}: ${response.status}`;
  return Object.assign(new Error(message), { status: response.status, code: body?.code, question: body?.question });
}

export default apiClient;
