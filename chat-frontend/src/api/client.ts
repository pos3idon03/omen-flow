import axios from 'axios';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { renewSignIn, sendAgain } from '../stores/signIn';
import { formatApiErrorMessage } from '../utils/formatApiErrorMessage';

const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_URL || '/api',
  headers: { 'Content-Type': 'application/json' },
});

apiClient.interceptors.request.use((config) => {
  const token = localStorage.getItem(AUTH_TOKEN_KEY);
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    if (error.response?.status === 401) {
      const answer = await sendAgain(apiClient, error);
      if (answer) return answer;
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
      refused: error.response?.data?.refused,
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

/** `fetch` as the person who is signed in. Asks once more when the token had run out and there is a new one. */
export async function fetchSignedIn(url: string, init: RequestInit = {}): Promise<Response> {
  const ask = () => fetch(url, { ...init, headers: { ...getAuthHeaders(), ...(init.headers as Record<string, string>) } });
  const sent = localStorage.getItem(AUTH_TOKEN_KEY);
  const response = await ask();
  return response.status === 401 && (await renewSignIn(sent)) ? ask() : response;
}

/** The server's sentence for a refused `fetch`, with its status, code and open question, or the fallback. */
export async function refusal(
  response: Response,
  fallback: string,
): Promise<Error & { status: number; code?: string; question?: object; refused?: boolean }> {
  const body = await response.json().catch(() => null);
  const message = formatApiErrorMessage(body) ?? `${fallback}: ${response.status}`;
  return Object.assign(new Error(message), {
    status: response.status, code: body?.code, question: body?.question, refused: body?.refused,
  });
}

export default apiClient;
