import axios from 'axios';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { sendAgain } from '../stores/signIn';
import { formatApiErrorMessage } from '../utils/formatApiErrorMessage';

/** Here a 401 is about what was typed, or is the answer whether the sign-in has ended. */
const ASKS_WHO = new Set([
  '/auth/login', '/auth/signup', '/auth/2fa/verify', '/auth/forgot-password', '/auth/reset-password', '/auth/me',
]);

/** Same-origin calls to auth-gateway: /auth/* and /admin/* */
const gatewayClient = axios.create({
  baseURL: '',
  headers: { 'Content-Type': 'application/json' },
});

gatewayClient.interceptors.request.use((config) => {
  const token = localStorage.getItem(AUTH_TOKEN_KEY);
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

gatewayClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    if (error.response?.status === 401 && !ASKS_WHO.has(error.config?.url)) {
      const answer = await sendAgain(gatewayClient, error);
      if (answer) return answer;
    }
    const formatted = formatApiErrorMessage(error.response?.data);
    const message =
      formatted || error.message || 'An unexpected error occurred';
    return Promise.reject(Object.assign(new Error(message), { status: error.response?.status }));
  },
);

export default gatewayClient;
