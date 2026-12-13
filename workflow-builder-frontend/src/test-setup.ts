import '@testing-library/jest-dom';
import axios, { AxiosError } from 'axios';

// jsdom has none.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

// No test reaches a server. What it does not mock fails at once, like a lost connection.
axios.defaults.adapter = (config) => Promise.reject(new AxiosError(`No network in tests: ${config.url}`, 'ERR_NETWORK', config));
globalThis.fetch = (url) => Promise.reject(new TypeError(`No network in tests: ${url}`));
