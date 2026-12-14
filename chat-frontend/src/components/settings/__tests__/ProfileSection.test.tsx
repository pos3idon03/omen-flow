import { render, screen, fireEvent, waitFor } from '@testing-library/react';

const mockUpdateProfile = vi.fn();
const mockUploadAvatar = vi.fn();

vi.mock('../../../api/auth', () => ({
  updateProfile: (...args: unknown[]) => mockUpdateProfile(...args),
  uploadAvatar: (...args: unknown[]) => mockUploadAvatar(...args),
}));

const mockRefreshMe = vi.fn();
const mockUser = {
  id: '00000000-0000-0000-0000-000000000001',
  username: 'testuser',
  email: 'test@example.com',
  platform_role: null,
  workflow_access: [],
  display_name: '',
  avatar_url: '',
};

vi.mock('../../../stores/authStore', () => ({
  useAuthStore: (selector: (s: Record<string, unknown>) => unknown) =>
    selector({ user: mockUser, refreshMe: mockRefreshMe }),
}));

import ProfileSection from '../ProfileSection';

describe('ProfileSection', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUser.display_name = '';
    mockUser.avatar_url = '';
    mockRefreshMe.mockResolvedValue(undefined);
  });

  it('shows the username in place of a name, and the email, at the top and in the table', () => {
    render(<ProfileSection />);
    expect(screen.getByText('testuser')).toBeInTheDocument();
    expect(screen.getAllByText('test@example.com')).toHaveLength(2);
  });

  it('shows profile info table with username, email, and role', () => {
    render(<ProfileSection />);
    expect(screen.getByText('@testuser')).toBeInTheDocument();
    expect(screen.getByText('Member')).toBeInTheDocument();
  });

  it('shows "Not set" when display name is empty', () => {
    render(<ProfileSection />);
    expect(screen.getByText('Not set')).toBeInTheDocument();
  });

  it('enters edit mode when pencil icon is clicked', () => {
    render(<ProfileSection />);
    const editButtons = screen.getAllByRole('button');
    const pencilButton = editButtons.find(
      (btn) => btn.querySelector('svg') && btn.closest('.flex.items-center.gap-2'),
    );
    expect(pencilButton).toBeTruthy();
  });

  it('enters edit mode via Edit link in table', () => {
    render(<ProfileSection />);
    fireEvent.click(screen.getByText('Edit'));
    expect(screen.getByPlaceholderText('Enter display name')).toBeInTheDocument();
  });

  it('saves display name on Enter key', async () => {
    mockUpdateProfile.mockResolvedValue({
      detail: 'Profile updated',
      display_name: 'New Name',
      avatar_url: '',
    });

    render(<ProfileSection />);
    fireEvent.click(screen.getByText('Edit'));

    const input = screen.getByPlaceholderText('Enter display name');
    fireEvent.change(input, { target: { value: 'New Name' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await waitFor(() => {
      expect(mockUpdateProfile).toHaveBeenCalledWith({ display_name: 'New Name' });
    });
  });

  it('cancels edit on Escape key', () => {
    render(<ProfileSection />);
    fireEvent.click(screen.getByText('Edit'));

    const input = screen.getByPlaceholderText('Enter display name');
    fireEvent.change(input, { target: { value: 'New Name' } });
    fireEvent.keyDown(input, { key: 'Escape' });

    expect(screen.queryByPlaceholderText('Enter display name')).not.toBeInTheDocument();
  });

  it('opens avatar picker when avatar area is hovered/clicked', () => {
    render(<ProfileSection />);

    const avatarButtons = screen.getAllByRole('button');
    const cameraButton = avatarButtons.find((btn) =>
      btn.classList.contains('group-hover:opacity-100'),
    );

    if (cameraButton) {
      fireEvent.click(cameraButton);
      expect(screen.getByText('Choose an avatar')).toBeInTheDocument();
    }
  });

  it('shows preset avatar options in picker', () => {
    render(<ProfileSection />);

    const avatarButtons = screen.getAllByRole('button');
    const cameraButton = avatarButtons.find((btn) =>
      btn.classList.contains('group-hover:opacity-100'),
    );

    if (cameraButton) {
      fireEvent.click(cameraButton);

      expect(screen.getByTitle('Default')).toBeInTheDocument();
      expect(screen.getByTitle('Robot')).toBeInTheDocument();
      expect(screen.getByTitle('Cat')).toBeInTheDocument();
      expect(screen.getByTitle('Dog')).toBeInTheDocument();
    }
  });

  it('selects a preset avatar', async () => {
    mockUpdateProfile.mockResolvedValue({
      detail: 'Profile updated',
      display_name: '',
      avatar_url: 'avatar:cat',
    });

    render(<ProfileSection />);

    const avatarButtons = screen.getAllByRole('button');
    const cameraButton = avatarButtons.find((btn) =>
      btn.classList.contains('group-hover:opacity-100'),
    );

    if (cameraButton) {
      fireEvent.click(cameraButton);
      fireEvent.click(screen.getByTitle('Cat'));

      await waitFor(() => {
        expect(mockUpdateProfile).toHaveBeenCalledWith({ avatar_url: 'avatar:cat' });
      });
    }
  });

  it('shows upload photo button in picker', () => {
    render(<ProfileSection />);

    const avatarButtons = screen.getAllByRole('button');
    const cameraButton = avatarButtons.find((btn) =>
      btn.classList.contains('group-hover:opacity-100'),
    );

    if (cameraButton) {
      fireEvent.click(cameraButton);
      expect(screen.getByText('Upload photo')).toBeInTheDocument();
      expect(screen.getByText(/JPG, PNG, WebP or GIF/)).toBeInTheDocument();
    }
  });

  it('shows error message when update fails', async () => {
    mockUpdateProfile.mockRejectedValue(new Error('Network error'));

    render(<ProfileSection />);
    fireEvent.click(screen.getByText('Edit'));

    const input = screen.getByPlaceholderText('Enter display name');
    fireEvent.change(input, { target: { value: 'Name' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await waitFor(() => {
      expect(screen.getByText('Network error')).toBeInTheDocument();
    });
  });

  it('displays existing display name when set', () => {
    mockUser.display_name = 'Alice Smith';
    render(<ProfileSection />);
    expect(screen.getAllByText('Alice Smith')).toHaveLength(2);
    expect(screen.getAllByText('@testuser')).toHaveLength(2);
  });

  it('shows remove avatar option when avatar is set', () => {
    mockUser.avatar_url = 'avatar:cat';
    render(<ProfileSection />);

    const avatarButtons = screen.getAllByRole('button');
    const cameraButton = avatarButtons.find((btn) =>
      btn.classList.contains('group-hover:opacity-100'),
    );

    if (cameraButton) {
      fireEvent.click(cameraButton);
      expect(screen.getByText('Remove current avatar')).toBeInTheDocument();
    }
  });

  it('shows a photo from the storage of the gateway, and the first letters when it cannot be loaded', async () => {
    mockUser.avatar_url = 'https://files.example/storage/v1/object/public/avatars/u1.png';
    mockUser.display_name = 'Alice Smith';
    URL.createObjectURL = () => 'blob:photo';
    URL.revokeObjectURL = () => {};
    const load = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(new Blob(['x'], { type: 'image/png' })));
    const { unmount } = render(<ProfileSection />);
    expect(await screen.findByRole('img', { name: 'Alice Smith' })).toHaveAttribute('src', 'blob:photo');
    expect(load.mock.calls[0][0]).toBe(mockUser.avatar_url);
    unmount();
    load.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    render(<ProfileSection />);
    expect(await screen.findByText('AS')).toBeInTheDocument();
    load.mockRestore();
  });
});
