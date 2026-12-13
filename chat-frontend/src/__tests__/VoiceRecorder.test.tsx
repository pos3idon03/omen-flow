import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import VoiceRecorder from '../components/shared/VoiceRecorder';

let recorder: Recorder | null = null;
/** Like in a browser: a recording ends when its microphone is turned off. */
const track = { stop: vi.fn(() => { if (recorder?.state === 'recording') recorder.stop(); }) };
const getUserMedia = vi.fn();

class Recorder {
  state = 'inactive';
  ondataavailable?: (e: { data: Blob }) => void;
  onstop?: () => void;
  constructor(readonly stream: object) { recorder = this; }
  start() { this.state = 'recording'; }
  stop() {
    this.state = 'inactive';
    this.ondataavailable?.({ data: new Blob(['sound']) });
    this.onstop?.();
  }
}

beforeEach(() => {
  vi.clearAllMocks();
  recorder = null;
  getUserMedia.mockResolvedValue({ getTracks: () => [track] });
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } });
  vi.stubGlobal('MediaRecorder', Recorder);
});
afterEach(() => vi.unstubAllGlobals());

const press = (detail = 1) => act(async () => { fireEvent.click(screen.getByRole('button'), { detail }); });

it('gives the recording and turns the microphone off when it is stopped', async () => {
  const onRecorded = vi.fn();
  render(<VoiceRecorder onRecorded={onRecorded} />);
  await press();
  expect(screen.getByText('0:00')).toBeInTheDocument();
  await press();
  expect(onRecorded.mock.calls[0][0]).toBeInstanceOf(File);
  expect(track.stop).toHaveBeenCalledTimes(1);
});

it('does not listen after a double click on Send, whose place it takes', async () => {
  render(<VoiceRecorder onRecorded={vi.fn()} />);
  await press(2);
  expect(getUserMedia).not.toHaveBeenCalled();
});

it('turns the microphone off and sends nothing when the person leaves the page', async () => {
  const onRecorded = vi.fn();
  const { unmount } = render(<VoiceRecorder onRecorded={onRecorded} />);
  await press();
  unmount();
  expect(track.stop).toHaveBeenCalled();
  expect(onRecorded).not.toHaveBeenCalled();
});

it('does not turn the microphone on when the person left before they allowed it', async () => {
  let allow!: (stream: object) => void;
  getUserMedia.mockReturnValue(new Promise((resolve) => { allow = resolve; }));
  const { unmount } = render(<VoiceRecorder onRecorded={vi.fn()} />);
  await press();
  unmount();
  await act(async () => allow({ getTracks: () => [track] }));
  expect(track.stop).toHaveBeenCalledTimes(1);
});
