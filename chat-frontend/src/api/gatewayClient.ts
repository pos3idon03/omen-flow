import axios from 'axios';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { useAuthStore } from '../stores/authStore';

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
      return new Promise(() => {});
    }
    const detail =
      error.response?.data?.detail ||
      error.response?.data?.message ||
      error.message ||
      'An unexpected error occurred';
    return Promise.reject(Object.assign(new Error(typeof detail === 'string' ? detail : JSON.stringify(detail)), {
      status: error.response?.status,
    }));
  },
);

export default gatewayClient;
