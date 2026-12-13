import axios from 'axios';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { useAuthStore } from '../stores/authStore';
import { formatApiErrorMessage } from '../utils/formatApiErrorMessage';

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
  (error) => {
    if (error.response?.status === 401 && !error.config?.url?.startsWith('/auth/')) {
      useAuthStore.getState().clearSession();
      window.location.replace('/signin');
      return Promise.reject(error);
    }
    const formatted = formatApiErrorMessage(error.response?.data);
    const message =
      formatted || error.message || 'An unexpected error occurred';
    return Promise.reject(Object.assign(new Error(message), { status: error.response?.status }));
  },
);

export default gatewayClient;
