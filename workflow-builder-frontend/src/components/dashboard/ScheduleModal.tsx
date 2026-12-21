import { useEffect, useState } from 'react';
import Modal from '../shared/Modal';
import Select from '../shared/Select';
import Input from '../shared/Input';
import Button from '../shared/Button';
import { AlertTriangle, Info } from 'lucide-react';
import type { IntervalPreset, UpsertScheduleRequest, WorkflowSchedule } from '../../types/schedule';

const INTERVAL_OPTIONS: { value: IntervalPreset; label: string }[] = [
  { value: '1m', label: 'Every 1 minute' },
  { value: '15m', label: 'Every 15 minutes' },
  { value: '30m', label: 'Every 30 minutes' },
  { value: '1h', label: 'Every 1 hour' },
  { value: '12h', label: 'Every 12 hours' },
  { value: '1d', label: 'Every 1 day' },
  { value: '3d', label: 'Every 3 days' },
  { value: '1w', label: 'Every 1 week' },
  { value: '2w', label: 'Every 2 weeks' },
  { value: '1M', label: 'Every 1 month' },
  { value: '1y', label: 'Every 1 year' },
  { value: 'custom', label: 'Custom (cron)' },
];

function toLocalDatetime(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  const offset = d.getTimezoneOffset();
  const local = new Date(d.getTime() - offset * 60_000);
  return local.toISOString().slice(0, 16);
}

function toISOString(localDatetime: string): string {
  if (!localDatetime) return '';
  return new Date(localDatetime).toISOString();
}

interface ScheduleModalProps {
  open: boolean;
  onClose: () => void;
  onSave: (data: UpsertScheduleRequest) => Promise<void>;
  onDelete: () => Promise<void>;
  currentSchedule: WorkflowSchedule | null;
}

export default function ScheduleModal({
  open,
  onClose,
  onSave,
  onDelete,
  currentSchedule,
}: ScheduleModalProps) {
  const [intervalPreset, setIntervalPreset] = useState<IntervalPreset>('30m');
  const [cronExpression, setCronExpression] = useState('');
  const [prompt, setPrompt] = useState('');
  const [startAt, setStartAt] = useState('');
  const [endAt, setEndAt] = useState('');
  const [loading, setLoading] = useState(false);
  const [showCronInfo, setShowCronInfo] = useState(false);

  useEffect(() => {
    if (!open) return;
    if (currentSchedule) {
      setIntervalPreset(currentSchedule.interval_preset as IntervalPreset);
      setCronExpression(currentSchedule.cron_expression ?? '');
      setPrompt(currentSchedule.prompt ?? '');
      setStartAt(toLocalDatetime(currentSchedule.start_at));
      setEndAt(toLocalDatetime(currentSchedule.end_at));
    } else {
      setIntervalPreset('30m');
      setCronExpression('');
      setPrompt('');
      const now = new Date();
      const offset = now.getTimezoneOffset();
      const local = new Date(now.getTime() - offset * 60_000);
      setStartAt(local.toISOString().slice(0, 16));
      setEndAt('');
    }
    setShowCronInfo(false);
  }, [open, currentSchedule]);

  const handleSave = async () => {
    if (!startAt) return;
    if (intervalPreset === 'custom' && !cronExpression.trim()) return;

    setLoading(true);
    try {
      const data: UpsertScheduleRequest = {
        interval_preset: intervalPreset,
        prompt: prompt.trim(),
        start_at: toISOString(startAt),
        end_at: endAt ? toISOString(endAt) : null,
      };
      if (intervalPreset === 'custom') {
        data.cron_expression = cronExpression.trim();
      }
      await onSave(data);
      onClose();
    } finally {
      setLoading(false);
    }
  };

  const handleDelete = async () => {
    setLoading(true);
    try {
      await onDelete();
      onClose();
    } finally {
      setLoading(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="Schedule Workflow">
      <div className="space-y-5">
        {currentSchedule?.needs_resave && (
          <p role="alert" className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-400">
            <AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden />
            This workflow changed since the schedule was saved, so scheduled runs are paused. Save the schedule to run it
            with your accounts.
          </p>
        )}
        {currentSchedule?.runs_as && (
          <p className="text-sm text-spotify-silver">Runs with the connected accounts of {currentSchedule.runs_as}</p>
        )}
        <Select
          label="Run interval"
          options={INTERVAL_OPTIONS}
          value={intervalPreset}
          onChange={(e) => setIntervalPreset(e.target.value as IntervalPreset)}
        />

        {intervalPreset === 'custom' && (
          <div>
            <div className="flex items-center gap-2 mb-1.5">
              <label className="text-sm text-spotify-silver font-medium">
                Cron expression
              </label>
              <button
                type="button"
                onClick={() => setShowCronInfo(!showCronInfo)}
                className="text-spotify-silver hover:text-spotify-white transition-colors"
                title="Cron syntax help"
              >
                <Info size={14} />
              </button>
            </div>
            {showCronInfo && (
              <div className="bg-spotify-gray/50 rounded-lg p-3 mb-2 text-xs text-spotify-silver space-y-1">
                <p className="font-medium text-spotify-white">Cron format: * * * * *</p>
                <div className="grid grid-cols-5 gap-1 text-center">
                  <span>Minute</span>
                  <span>Hour</span>
                  <span>Day of Month</span>
                  <span>Month</span>
                  <span>Day of Week</span>
                </div>
                <div className="grid grid-cols-5 gap-1 text-center text-spotify-lightgray">
                  <span>0-59</span>
                  <span>0-23</span>
                  <span>1-31</span>
                  <span>1-12</span>
                  <span>0-6</span>
                </div>
                <p className="mt-1">
                  Use <code className="bg-spotify-gray px-1 rounded">*</code> for any,{' '}
                  <code className="bg-spotify-gray px-1 rounded">*/N</code> for every N units.
                  Example: <code className="bg-spotify-gray px-1 rounded">*/10 * * * *</code> = every 10 min.
                </p>
              </div>
            )}
            <input
              type="text"
              value={cronExpression}
              onChange={(e) => setCronExpression(e.target.value)}
              placeholder="* * * * *"
              className="spotify-input w-full font-mono"
            />
          </div>
        )}

        <div className="flex flex-col gap-1.5">
          <label htmlFor="schedule-prompt" className="text-sm text-spotify-silver font-medium">
            Prompt
          </label>
          <textarea
            id="schedule-prompt"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="Enter the prompt to send when this schedule triggers..."
            rows={3}
            className="spotify-input w-full resize-y"
          />
        </div>

        <Input
          label="Starting from"
          type="datetime-local"
          value={startAt}
          onChange={(e) => setStartAt(e.target.value)}
        />

        <Input
          label="Ending on (optional)"
          type="datetime-local"
          value={endAt}
          onChange={(e) => setEndAt(e.target.value)}
        />
        {!endAt && (
          <p className="text-xs text-spotify-silver -mt-3">
            No end date — runs indefinitely until manually stopped.
          </p>
        )}

        <div className="flex items-center justify-between pt-2 border-t border-spotify-gray">
          <div>
            {currentSchedule && (
              <Button
                variant="secondary"
                onClick={handleDelete}
                disabled={loading}
                className="text-red-400 hover:text-red-300"
              >
                Remove Schedule
              </Button>
            )}
          </div>
          <div className="flex gap-3">
            <Button variant="secondary" onClick={onClose}>
              Cancel
            </Button>
            <Button
              onClick={handleSave}
              disabled={loading || !startAt || (intervalPreset === 'custom' && !cronExpression.trim())}
            >
              {loading ? 'Saving...' : currentSchedule ? 'Update Schedule' : 'Set Schedule'}
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
