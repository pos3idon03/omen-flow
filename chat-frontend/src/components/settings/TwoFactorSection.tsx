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
    return <p className="text-sm text-ink-muted">Loading…</p>;
  }

  if (step === 'enabled') {
    return (
      <div className="space-y-3">
        <div className="flex items-center gap-2">
          <span className="inline-block w-2 h-2 rounded-full bg-success" />
          <h2 ref={titleRef} tabIndex={-1} className="rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-focus text-sm text-ink">
            Two-factor authentication is enabled
          </h2>
        </div>
        <p className="text-xs text-ink-subtle">
          Authenticator app configured &middot; {recoveryCodesRemaining} recovery codes remaining
        </p>
        {passwordForm === 'open' ? (
          <PasswordForm
            label="Enter your password to disable 2FA"
            action="Disable 2FA"
            busyAction="Disabling…"
            variant="danger"
            onSubmit={handleDisable}
            onCancel={() => setPasswordForm('closed')}
          />
        ) : (
          <button
            type="button"
            autoFocus={passwordForm === 'closed'}
            onClick={() => setPasswordForm('open')}
            className="btn btn-secondary btn-sm"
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
        <h2 ref={titleRef} tabIndex={-1} className="rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-focus text-sm font-medium text-ink">
          Scan the QR code
        </h2>
        <p className="text-sm text-ink-muted">
          Scan the QR code with your authenticator app (e.g. Google Authenticator, Authy).
        </p>
        <div className="flex justify-center">
          <img src={qrCodeUri} alt="TOTP QR Code" className="rounded-lg" />
        </div>
        <div>
          <p className="text-xs text-ink-muted mb-1">Or enter this key manually:</p>
          <code className="block text-xs text-ink bg-surface-sunken rounded px-3 py-2 font-mono select-all break-all">
            {totpSecret}
          </code>
        </div>
        {showRecoveryCodes ? (
          <div>
            <p className="text-xs text-ink-muted mb-2">
              Save these recovery codes in a safe place. Each code can only be used once.
            </p>
            <div className="grid grid-cols-2 gap-1">
              {recoveryCodes.map((c) => (
                <code key={c} className="text-xs text-ink bg-surface-sunken rounded px-2 py-1 font-mono">
                  {c}
                </code>
              ))}
            </div>
          </div>
        ) : (
          <button
            type="button"
            onClick={() => setShowRecoveryCodes(true)}
            className="text-xs text-accent-ink hover:underline"
          >
            Show recovery codes
          </button>
        )}
        <button
          type="button"
          onClick={() => setStep('verify-code')}
          className="btn btn-primary btn-md"
        >
          Continue
        </button>
        {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      </div>
    );
  }

  if (step === 'verify-code') {
    return (
      <form onSubmit={handleVerify} className="space-y-3">
        <h2 ref={titleRef} tabIndex={-1} className="rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-focus text-sm font-medium text-ink">
          Confirm with a code
        </h2>
        <p className="text-sm text-ink-muted">
          Enter the 6-digit code from your authenticator app to confirm setup.
        </p>
        <div>
          <label htmlFor={codeId} className="block text-xs text-ink-muted mb-1">Verification Code</label>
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
            className="field w-full"
            placeholder="000000"
            required
          />
        </div>
        {error && <p id={`${codeId}-error`} role="alert" className="text-xs text-danger">{error}</p>}
        <div className="flex gap-2">
          <button
            type="submit"
            disabled={loading || code.length !== 6}
            className="btn btn-primary btn-md"
          >
            {loading ? 'Verifying…' : 'Verify & Enable'}
          </button>
          <button
            type="button"
            onClick={() => { setStep('show-qr'); setCode(''); setError(null); }}
            className="btn btn-secondary btn-md"
          >
            Back
          </button>
        </div>
      </form>
    );
  }

  return (
    <div className="space-y-3">
      <p className="text-sm text-ink-muted">
        Add an extra layer of security by enabling authenticator-app-based two-factor authentication.
      </p>
      {passwordForm === 'open' ? (
        <PasswordForm
          label="Enter your password to enable 2FA"
          action="Continue"
          busyAction="Checking…"
          variant="primary"
          onSubmit={handleSetup}
          onCancel={() => setPasswordForm('closed')}
        />
      ) : (
        <button
          type="button"
          autoFocus={passwordForm === 'closed'}
          onClick={() => setPasswordForm('open')}
          className="btn btn-primary btn-md"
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
  variant: 'primary' | 'danger';
  onSubmit: (password: string) => Promise<void>;
  onCancel: () => void;
}

/** The password is only in this form, so it is gone as soon as the form is closed. */
function PasswordForm({ label, action, busyAction, variant, onSubmit, onCancel }: PasswordFormProps) {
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
      <label htmlFor={id} className="block text-xs text-ink-muted">{label}</label>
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
        className="field w-full"
        required
      />
      {error && <p id={`${id}-error`} role="alert" className="text-xs text-danger">{error}</p>}
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={busy}
          className={`btn ${variant === 'danger' ? 'btn-danger' : 'btn-primary'} btn-md`}
        >
          {busy ? busyAction : action}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onCancel}
          className="btn btn-secondary btn-md"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
