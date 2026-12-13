import { useState, useEffect, useId, useRef } from 'react';
import * as authApi from '../../api/auth';

type TwoFactorStep = 'loading' | 'disabled' | 'show-qr' | 'verify-code' | 'enabled';

export default function TwoFactorSection() {
  const [step, setStep] = useState<TwoFactorStep>('loading');
  const [qrCodeUri, setQrCodeUri] = useState('');
  const [totpSecret, setTotpSecret] = useState('');
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>([]);
  const [recoveryCodesRemaining, setRecoveryCodesRemaining] = useState(0);
  const [code, setCode] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // After 'closed' the focus goes to the button that takes the place of the form.
  const [passwordForm, setPasswordForm] = useState<'unused' | 'open' | 'closed'>('unused');
  const [showRecoveryCodes, setShowRecoveryCodes] = useState(false);
  const codeId = useId();
  const codeRef = useRef<HTMLInputElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const stepBefore = useRef(step);

  // What had the focus goes away with its step. On the title of the next one, a screen reader says where the person is.
  useEffect(() => {
    if (stepBefore.current !== 'loading') titleRef.current?.focus();
    stepBefore.current = step;
  }, [step]);

  useEffect(() => {
    loadStatus();
  }, []);

  const loadStatus = async () => {
    try {
      const status = await authApi.get2FAStatus();
      if (status.enabled) {
        setRecoveryCodesRemaining(status.recovery_codes_remaining);
        setStep('enabled');
      } else {
        setStep('disabled');
      }
    } catch {
      setStep('disabled');
    }
  };

  const handleSetup = async (password: string) => {
    const result = await authApi.setup2FA(password);
    setQrCodeUri(result.qr_code_uri);
    setTotpSecret(result.secret);
    setRecoveryCodes(result.recovery_codes);
    setPasswordForm('unused');
    setStep('show-qr');
  };

  const handleVerify = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await authApi.verifySetup2FA(code);
      setRecoveryCodesRemaining(recoveryCodes.length);
      setStep('enabled');
      setCode('');
      setQrCodeUri('');
      setTotpSecret('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Verification failed');
      codeRef.current?.focus();
    } finally {
      setLoading(false);
    }
  };

  const handleDisable = async (password: string) => {
    await authApi.disable2FA(password);
    setStep('disabled');
    setPasswordForm('closed');
    setRecoveryCodes([]);
  };

  if (step === 'loading') {
    return <p className="text-sm text-spotify-silver">Loading…</p>;
  }

  if (step === 'enabled') {
    return (
      <div className="space-y-3">
        <div className="flex items-center gap-2">
          <span className="inline-block w-2 h-2 rounded-full bg-green-400" />
          <h2 ref={titleRef} tabIndex={-1} className="rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green text-sm text-spotify-white">
            Two-factor authentication is enabled
          </h2>
        </div>
        <p className="text-xs text-spotify-lightgray">
          Authenticator app configured &middot; {recoveryCodesRemaining} recovery codes remaining
        </p>
        {passwordForm === 'open' ? (
          <PasswordForm
            label="Enter your password to disable 2FA"
            action="Disable 2FA"
            busyAction="Disabling…"
            actionColor="bg-red-600 hover:bg-red-700"
            onSubmit={handleDisable}
            onCancel={() => setPasswordForm('closed')}
          />
        ) : (
          <button
            type="button"
            autoFocus={passwordForm === 'closed'}
            onClick={() => setPasswordForm('open')}
            className="px-3 py-1.5 rounded bg-spotify-gray text-spotify-silver text-xs hover:text-spotify-white"
          >
            Disable 2FA
          </button>
        )}
      </div>
    );
  }

  if (step === 'show-qr') {
    return (
      <div className="space-y-4">
        <h2 ref={titleRef} tabIndex={-1} className="rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green text-sm font-medium text-spotify-white">
          Scan the QR code
        </h2>
        <p className="text-sm text-spotify-silver">
          Scan the QR code with your authenticator app (e.g. Google Authenticator, Authy).
        </p>
        <div className="flex justify-center">
          <img src={qrCodeUri} alt="TOTP QR Code" className="rounded-lg" />
        </div>
        <div>
          <p className="text-xs text-spotify-silver mb-1">Or enter this key manually:</p>
          <code className="block text-xs text-spotify-white bg-spotify-gray rounded px-3 py-2 font-mono select-all break-all">
            {totpSecret}
          </code>
        </div>
        {showRecoveryCodes ? (
          <div>
            <p className="text-xs text-spotify-silver mb-2">
              Save these recovery codes in a safe place. Each code can only be used once.
            </p>
            <div className="grid grid-cols-2 gap-1">
              {recoveryCodes.map((c) => (
                <code key={c} className="text-xs text-spotify-white bg-spotify-gray rounded px-2 py-1 font-mono">
                  {c}
                </code>
              ))}
            </div>
          </div>
        ) : (
          <button
            type="button"
            onClick={() => setShowRecoveryCodes(true)}
            className="text-xs text-spotify-green hover:underline"
          >
            Show recovery codes
          </button>
        )}
        <button
          type="button"
          onClick={() => setStep('verify-code')}
          className="px-4 py-2 rounded bg-spotify-green text-white text-sm font-medium hover:opacity-90"
        >
          Continue
        </button>
        {error && <p role="alert" className="text-xs text-spotify-red">{error}</p>}
      </div>
    );
  }

  if (step === 'verify-code') {
    return (
      <form onSubmit={handleVerify} className="space-y-3">
        <h2 ref={titleRef} tabIndex={-1} className="rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green text-sm font-medium text-spotify-white">
          Confirm with a code
        </h2>
        <p className="text-sm text-spotify-silver">
          Enter the 6-digit code from your authenticator app to confirm setup.
        </p>
        <div>
          <label htmlFor={codeId} className="block text-xs text-spotify-silver mb-1">Verification Code</label>
          <input
            ref={codeRef}
            id={codeId}
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            aria-invalid={!!error}
            aria-describedby={error ? `${codeId}-error` : undefined}
            maxLength={6}
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
            className="spotify-input w-full"
            placeholder="000000"
            required
          />
        </div>
        {error && <p id={`${codeId}-error`} role="alert" className="text-xs text-spotify-red">{error}</p>}
        <div className="flex gap-2">
          <button
            type="submit"
            disabled={loading || code.length !== 6}
            className="px-4 py-2 rounded bg-spotify-green text-white text-sm font-medium hover:opacity-90 disabled:opacity-50"
          >
            {loading ? 'Verifying…' : 'Verify & Enable'}
          </button>
          <button
            type="button"
            onClick={() => { setStep('show-qr'); setCode(''); setError(null); }}
            className="px-4 py-2 rounded bg-spotify-gray text-spotify-silver text-sm hover:text-spotify-white"
          >
            Back
          </button>
        </div>
      </form>
    );
  }

  return (
    <div className="space-y-3">
      <p className="text-sm text-spotify-silver">
        Add an extra layer of security by enabling authenticator-app-based two-factor authentication.
      </p>
      {passwordForm === 'open' ? (
        <PasswordForm
          label="Enter your password to enable 2FA"
          action="Continue"
          busyAction="Checking…"
          actionColor="bg-spotify-green hover:opacity-90"
          onSubmit={handleSetup}
          onCancel={() => setPasswordForm('closed')}
        />
      ) : (
        <button
          type="button"
          autoFocus={passwordForm === 'closed'}
          onClick={() => setPasswordForm('open')}
          className="px-4 py-2 rounded bg-spotify-green text-white text-sm font-medium hover:opacity-90"
        >
          Enable 2FA
        </button>
      )}
    </div>
  );
}

interface PasswordFormProps {
  label: string;
  action: string;
  busyAction: string;
  actionColor: string;
  onSubmit: (password: string) => Promise<void>;
  onCancel: () => void;
}

/** The password is only in this form, so it is gone as soon as the form is closed. */
function PasswordForm({ label, action, busyAction, actionColor, onSubmit, onCancel }: PasswordFormProps) {
  const id = useId();
  const fieldRef = useRef<HTMLInputElement>(null);
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await onSubmit(password);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'This did not work. Please try again.');
      setBusy(false);
      fieldRef.current?.focus();
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-2">
      <label htmlFor={id} className="block text-xs text-spotify-silver">{label}</label>
      <input
        ref={fieldRef}
        id={id}
        type="password"
        autoComplete="current-password"
        autoFocus
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        aria-invalid={!!error}
        aria-describedby={error ? `${id}-error` : undefined}
        className="spotify-input w-full"
        required
      />
      {error && <p id={`${id}-error`} role="alert" className="text-xs text-spotify-red">{error}</p>}
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={busy}
          className={`px-4 py-2 rounded text-white text-sm font-medium disabled:opacity-50 ${actionColor}`}
        >
          {busy ? busyAction : action}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onCancel}
          className="px-4 py-2 rounded bg-spotify-gray text-spotify-silver text-sm hover:text-spotify-white disabled:opacity-50"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
