# OMEN Chat Mobile App -- Capacitor Strategy

This document outlines the plan to package the OMEN chat-frontend React SPA as native iOS and Android apps using Capacitor.

## Why Capacitor

Capacitor wraps the existing Vite + React + TypeScript SPA inside a native WebView shell. This approach allows:

- Reuse of the entire existing codebase with zero rewrite
- Access to native device APIs (push notifications, biometrics, haptics, camera) via plugins
- A single codebase that deploys to web, iOS, and Android
- Incremental adoption -- start with the WebView shell, add native plugins over time

## Prerequisites

| Tool | Minimum Version | Notes |
|------|----------------|-------|
| Node.js | 18+ | Already in use |
| npm | 9+ | Already in use |
| Xcode | 15+ | macOS only, for iOS builds |
| Android Studio | Hedgehog+ | For Android builds, includes SDK + emulator |
| CocoaPods | 1.14+ | iOS dependency manager (`sudo gem install cocoapods`) |
| Capacitor CLI | 6+ | Installed as devDependency |

## Setup Steps

### 1. Install Capacitor

```bash
cd chat-frontend
npm install @capacitor/core @capacitor/cli
npx cap init "OMEN Chat" com.omen.chat --web-dir dist
```

This creates `capacitor.config.ts` at the project root.

### 2. Configure Capacitor

Edit `capacitor.config.ts`:

```typescript
import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  appId: 'com.omen.chat',
  appName: 'OMEN Chat',
  webDir: 'dist',
  server: {
    // In development, point to Vite dev server
    // url: 'http://192.168.x.x:3001',
    // cleartext: true,

    // In production, served from local assets (comment out url above)
    androidScheme: 'https',
  },
};

export default config;
```

### 3. Add Platforms

```bash
npx cap add ios
npx cap add android
```

This creates `ios/` and `android/` directories with native projects.

### 4. Build and Sync

```bash
npm run build          # Vite production build -> dist/
npx cap sync           # Copy dist/ + native plugins to platform projects
```

### 5. Run on Device/Emulator

```bash
npx cap open ios       # Opens Xcode
npx cap open android   # Opens Android Studio

# Or run directly
npx cap run ios --target <device-id>
npx cap run android --target <emulator-name>
```

## Environment / API URL Strategy

The current web deployment uses nginx to proxy `/api` and `/auth` paths to the backend services. On mobile, there is no nginx -- the app runs locally in a WebView. The API base URL must be an absolute URL.

### Approach: Build-time Environment Variable

Add a `VITE_MOBILE` flag and update the API clients:

```typescript
// src/api/client.ts
const baseURL = import.meta.env.VITE_MOBILE
  ? import.meta.env.VITE_API_URL    // absolute: https://api.omen.example.com
  : '/api';                          // relative: nginx proxy

// src/api/gatewayClient.ts
const baseURL = import.meta.env.VITE_MOBILE
  ? import.meta.env.VITE_AUTH_URL   // absolute: https://auth.omen.example.com
  : '';                              // same-origin
```

For mobile builds, set these in a `.env.mobile` file:

```env
VITE_MOBILE=true
VITE_API_URL=https://api.omen.example.com
VITE_AUTH_URL=https://auth.omen.example.com
VITE_NANGO_PUBLIC_URL=https://nango.omen.example.com
VITE_NANGO_CONNECT_URL=https://connect.nango.omen.example.com
```

Build with: `vite build --mode mobile`

## Native Plugin Roadmap

### Phase 1: Essential (Launch)

| Plugin | Purpose | Package |
|--------|---------|---------|
| Push Notifications | Alert users of new approvals and messages | `@capacitor/push-notifications` |
| Status Bar | Control status bar appearance | `@capacitor/status-bar` |
| Splash Screen | Native launch screen | `@capacitor/splash-screen` |
| Keyboard | Handle virtual keyboard events | `@capacitor/keyboard` |

### Phase 2: Enhanced UX

| Plugin | Purpose | Package |
|--------|---------|---------|
| Haptics | Tactile feedback on approve/reject | `@capacitor/haptics` |
| App (Lifecycle) | Handle background/foreground transitions | `@capacitor/app` |
| Local Notifications | Offline notification scheduling | `@capacitor/local-notifications` |
| Browser | In-app browser for Nango OAuth flows | `@capacitor/browser` |

### Phase 3: Advanced

| Plugin | Purpose | Package |
|--------|---------|---------|
| Biometric Auth | Face ID / fingerprint for app lock | `capacitor-native-biometric` |
| Camera | Attach photos to chat messages | `@capacitor/camera` |
| File System | Download and manage attachments | `@capacitor/filesystem` |
| Share | Share chat content to other apps | `@capacitor/share` |

## OAuth / Nango Handling

The current web app uses Nango's Connect UI, which opens a popup window for OAuth flows. On mobile, popups behave differently:

1. Install the Capacitor Browser plugin: `npm install @capacitor/browser`
2. Use the Browser plugin to open the Nango auth URL in an in-app browser tab
3. Register a custom URL scheme (`com.omen.chat://`) as the OAuth redirect URI
4. Handle the redirect back to the app via Capacitor's App URL listener:

```typescript
import { App } from '@capacitor/app';

App.addListener('appUrlOpen', (event) => {
  const url = new URL(event.url);
  if (url.pathname.includes('oauth/callback')) {
    // Extract connection ID, save via nangoSaveConnection
  }
});
```

5. Update the Nango configuration on the backend to include the mobile redirect URI

## SSE Streaming Considerations

The app uses `fetch()` with streaming response bodies for SSE-style communication. In Capacitor's WebView:

- **Android (Chrome WebView)**: Full support for `ReadableStream` from `fetch()`. No changes needed.
- **iOS (WKWebView)**: Supported on iOS 15+. For older versions, consider using the `EventSource` API or a polyfill.
- **Reconnection**: The existing `Last-Event-ID` reconnection logic in `subscribeRunEvents` works as-is.
- **Background behavior**: When the app goes to the background, WebView may suspend network connections. Use the App lifecycle plugin to:
  - Detect when the app returns to the foreground
  - Re-establish any dropped SSE connections
  - Fetch missed events using `Last-Event-ID`

## App Store Submission Checklist

### iOS (App Store)

- [ ] Apple Developer Program membership ($99/year)
- [ ] App icons: 1024x1024 for App Store, plus all required sizes
- [ ] Launch screen / splash screen configured in Xcode
- [ ] `Info.plist` descriptions for any permissions used (camera, notifications, etc.)
- [ ] App Transport Security: ensure all API calls use HTTPS
- [ ] Privacy policy URL
- [ ] Review guidelines compliance (no web-only clone)
- [ ] TestFlight beta testing before submission
- [ ] Screenshots for all required device sizes

### Android (Google Play)

- [ ] Google Play Developer account ($25 one-time)
- [ ] App signing key generated and securely stored
- [ ] Adaptive icon (foreground + background layers)
- [ ] Feature graphic (1024x500)
- [ ] Privacy policy URL
- [ ] Content rating questionnaire
- [ ] Target API level compliance (currently API 34+)
- [ ] ProGuard / R8 minification for release builds
- [ ] AAB (Android App Bundle) format for upload

## Suggested Project Structure Changes

```
chat-frontend/
  capacitor.config.ts          # Capacitor configuration
  ios/                         # Xcode project (gitignored contents, committed project files)
  android/                     # Android Studio project (same approach)
  src/
    utils/
      platform.ts              # Platform detection helpers
    hooks/
      useNativeFeatures.ts     # Capacitor plugin wrappers
  .env.mobile                  # Mobile-specific env vars
  scripts/
    build-mobile.sh            # npm run build --mode mobile && npx cap sync
```

### Platform Detection Helper

```typescript
// src/utils/platform.ts
import { Capacitor } from '@capacitor/core';

export const isNative = Capacitor.isNativePlatform();
export const platform = Capacitor.getPlatform(); // 'ios' | 'android' | 'web'
```

This can be used instead of `isMobile` from the UI store when behavior should differ specifically for native vs. mobile-web.

## Development Workflow

1. **Web development**: `npm run dev` (unchanged, hot reload on localhost:3001)
2. **Mobile testing with live reload**:
   ```bash
   # Start Vite dev server on LAN IP
   VITE_MOBILE=true npm run dev -- --host 0.0.0.0

   # Update capacitor.config.ts server.url to your LAN IP
   npx cap run ios --livereload --external
   ```
3. **Production mobile build**:
   ```bash
   npm run build -- --mode mobile
   npx cap sync
   npx cap open ios    # or android
   # Build archive in Xcode / Android Studio
   ```

## Timeline Estimate

| Phase | Scope | Estimate |
|-------|-------|----------|
| Setup | Capacitor init, platform projects, env config | 1-2 days |
| Core | Push notifications, splash screen, keyboard handling | 2-3 days |
| OAuth | Nango in-app browser flow + redirect handling | 1-2 days |
| Polish | App icons, launch screen, safe areas, testing | 2-3 days |
| Submission | App Store + Google Play submission and review | 3-5 days |
| **Total** | | **~2-3 weeks** |
