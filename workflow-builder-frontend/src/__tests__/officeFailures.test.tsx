import { beforeEach, describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import React from 'react';

vi.mock('pixi.js', () => {
  const initMock = vi.fn().mockResolvedValue(undefined);
  const destroyMock = vi.fn();
  return {
    Application: vi.fn().mockImplementation(() => ({
      init: initMock,
      destroy: destroyMock,
      canvas: document.createElement('canvas'),
      renderer: { events: {}, on: vi.fn(), off: vi.fn() },
      stage: { addChild: vi.fn(), removeChild: vi.fn() },
      screen: { width: 800, height: 600 },
    })),
    Container: vi.fn().mockImplementation(() => ({
      addChild: vi.fn(),
      removeChild: vi.fn(),
      removeChildren: vi.fn(() => []),
      destroy: vi.fn(),
      sortableChildren: false,
    })),
    Graphics: vi.fn().mockImplementation(() => ({
      rect: vi.fn(), roundRect: vi.fn(), circle: vi.fn(),
      fill: vi.fn(), stroke: vi.fn(), destroy: vi.fn(),
    })),
    Text: vi.fn().mockImplementation(() => ({
      anchor: { set: vi.fn() },
      position: { set: vi.fn() },
      destroy: vi.fn(),
    })),
    Sprite: vi.fn().mockImplementation(() => ({
      position: { set: vi.fn() },
      scale: { set: vi.fn() },
      destroy: vi.fn(),
    })),
    Texture: { EMPTY: {} },
    Rectangle: vi.fn(),
    Assets: { load: vi.fn().mockResolvedValue(undefined), add: vi.fn(), get: vi.fn() },
  };
});

vi.mock('../game/OfficeRenderer', () => ({
  default: React.forwardRef(function MockRenderer(_props: unknown, _ref: unknown) {
    return null;
  }),
}));

vi.mock('../game/assetLoader', () => ({
  loadCharacterAssets: vi.fn().mockResolvedValue(undefined),
  areAssetsLoaded: vi.fn().mockReturnValue(true),
  hashString: vi.fn().mockReturnValue(0),
  getCharacterParts: vi.fn().mockReturnValue({
    head: {}, torso: {}, bottom: {},
    headVariant: 'afro', torsoVariant: 'hoodie', bottomVariant: 'jeans',
  }),
}));

vi.mock('../api/departments', () => ({ listDepartments: vi.fn() }));
vi.mock('../api/jobPositions', () => ({ listOfficeJobPositions: vi.fn() }));
vi.mock('../api/office', () => ({ getStatusStreamUrl: () => 'http://localhost/stream' }));

import OfficePage from '../pages/OfficePage';
import { listDepartments } from '../api/departments';
import { listOfficeJobPositions } from '../api/jobPositions';
import { useDepartmentStore } from '../stores/departmentStore';
import { asRole } from './asRole';

const DEPARTMENT = { id: 'd1', name: 'Finance', description: '', color: '#4A90D9', icon: '' };

describe('the office when the server does not answer as it should', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    asRole('Builder');
    useDepartmentStore.setState({ departments: [], loading: false, error: null });
    vi.mocked(listOfficeJobPositions).mockResolvedValue({ job_positions: [], total: 0 });
  });

  it.each([
    ['departments that fail', () => vi.mocked(listDepartments).mockRejectedValue(new Error('down'))],
    ['departments that come as an empty answer', () => vi.mocked(listDepartments).mockResolvedValue({} as never)],
    ['job positions that fail', () => {
      vi.mocked(listDepartments).mockResolvedValue({ departments: [DEPARTMENT], total: 1 });
      vi.mocked(listOfficeJobPositions).mockRejectedValue(new Error('down'));
    }],
    ['job positions that come as an empty answer', () => {
      vi.mocked(listDepartments).mockResolvedValue({ departments: [DEPARTMENT], total: 1 });
      vi.mocked(listOfficeJobPositions).mockResolvedValue({} as never);
    }],
  ])('says so, and offers "Try again", for %s', async (_name, fail) => {
    fail();
    render(<OfficePage />);
    expect(await screen.findByRole('alert')).toHaveTextContent(/could not be loaded/i);
    expect(screen.queryByText(/No departments yet/)).toBeNull();

    vi.mocked(listDepartments).mockResolvedValue({ departments: [DEPARTMENT], total: 1 });
    vi.mocked(listOfficeJobPositions).mockResolvedValue({ job_positions: [], total: 0 });
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Finance')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows no alert when all is well', async () => {
    vi.mocked(listDepartments).mockResolvedValue({ departments: [], total: 0 });
    render(<OfficePage />);
    expect(await screen.findByText(/No departments yet/)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });
});
