/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_URL: string;
  readonly VITE_NANGO_PUBLIC_URL?: string;
  readonly VITE_NANGO_CONNECT_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
