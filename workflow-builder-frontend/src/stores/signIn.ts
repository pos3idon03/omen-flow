import type { AxiosError, AxiosInstance, AxiosResponse, InternalAxiosRequestConfig } from 'axios';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { noteEnd } from '../utils/signInEnd';
import { useAuthStore } from './authStore';

/** So long a refused text has to go back into its box before the page goes away. */
const TIME_TO_SETTLE_MS = 100;

const token = () => localStorage.getItem(AUTH_TOKEN_KEY);

let renewing: Promise<boolean> | null = null;
let isEnding = false;

/** Whether the gateway has said that the sign-in is over, so that the page goes away now. */
export const signInEnds = () => isEnding;

/** Leads to the sign-in page, once, however many requests find out. Not when there is a new token by then. */
function end(ended: string | null): void {
  if (isEnding || window.location.pathname === '/signin') return;
  isEnding = true;
  setTimeout(() => {
    isEnding = false;
    if (token() !== ended) return;
    const { user, clearSession } = useAuthStore.getState();
    const path = window.location.pathname;
    // Until the page is gone the guard shows that it loads, and does not go to the sign-in page itself.
    useAuthStore.setState({ hydrated: false });
    clearSession();
    noteEnd(user?.id, path);
    window.location.replace('/signin');
  }, TIME_TO_SETTLE_MS);
}

async function renew(old: string): Promise<boolean> {
  try {
    await useAuthStore.getState().refreshMe();
    return !!token();
  } catch (err) {
    if (token() !== old) return !!token();
    // Only the gateway knows whether the sign-in has ended. When it does not answer, nobody is signed out.
    if ((err as { status?: number }).status === 401) end(old);
    return false;
  }
}

/**
 * After a 401. A token lasts only minutes, and the gateway gives a new one for an old one while the sign-in
 * lasts. So no clock is needed, which would stand still in a hidden tab. `sent` is the token that was refused.
 * Returns whether to ask once more.
 */
export async function renewSignIn(sent: string | null): Promise<boolean> {
  if (isEnding) return false;
  const now = token();
  if (!now) {
    end(null);
    return false;
  }
  if (sent && sent !== now) return true;
  renewing ??= renew(now).finally(() => { renewing = null; });
  return renewing;
}

/** Sends a request again that was refused with 401, if there is a new token. Null: it stays refused. */
export async function sendAgain(client: AxiosInstance, error: AxiosError): Promise<AxiosResponse | null> {
  const config = error.config as (InternalAxiosRequestConfig & { isSecondTry?: boolean }) | undefined;
  if (config?.isSecondTry) return null;
  const sent = String(config?.headers?.Authorization ?? '').replace('Bearer ', '');
  if (!(await renewSignIn(sent || null)) || !config) return null;
  return client.request({ ...config, isSecondTry: true } as InternalAxiosRequestConfig);
}

/** After a change that ended all sign-ins of the person, this one too: the server gives a new one for this device. */
export function takeNewToken(accessToken?: string): void {
  if (!accessToken) return;
  localStorage.setItem(AUTH_TOKEN_KEY, accessToken);
  useAuthStore.setState({ accessToken });
}
