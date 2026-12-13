import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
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

vi.mock('../stores/departmentStore', () => ({
  useDepartmentStore: (selector: (s: Record<string, unknown>) => unknown) =>
    selector({
      departments: [],
      loading: false,
      error: null,
      fetchDepartments: vi.fn(),
      createDepartment: vi.fn(),
      updateDepartment: vi.fn(),
      deleteDepartment: vi.fn(),
    }),
}));

vi.mock('../api/jobPositions', () => ({
  listOfficeJobPositions: vi.fn().mockResolvedValue({ job_positions: [] }),
}));

vi.mock('../api/office', () => ({
  getStatusStreamUrl: () => 'http://localhost/stream',
}));

import OfficePage from '../pages/OfficePage';
import { asRole } from './asRole';

beforeEach(() => asRole('Builder'));

describe('OfficePage', () => {
  it('renders the top bar with office title', () => {
    render(<OfficePage />);
    expect(screen.getByText('MyCompany Office')).toBeInTheDocument();
  });

  it('renders Fit View and Refresh buttons', () => {
    render(<OfficePage />);
    expect(screen.getByText('Fit View')).toBeInTheDocument();
    expect(screen.getByText('Refresh')).toBeInTheDocument();
  });

  it('renders Departments sidebar heading', () => {
    render(<OfficePage />);
    expect(screen.getByText('Departments')).toBeInTheDocument();
  });

  it('shows empty state when no departments exist', () => {
    render(<OfficePage />);
    expect(
      screen.getByText('No departments yet. Create one to organize your job positions.'),
    ).toBeInTheDocument();
  });

  it('shows loading indicator before PixiJS app initializes', () => {
    render(<OfficePage />);
    expect(screen.getByText('Loading office view...')).toBeInTheDocument();
  });
});
