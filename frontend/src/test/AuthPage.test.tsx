import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import { I18nProvider } from '../contexts/I18nContext';
import { AuthPage } from '../features/auth/AuthPage';

const auth = vi.hoisted(() => ({
  account: null,
  authenticated: false,
  signIn: vi.fn(),
  changePassword: vi.fn(),
}));

vi.mock('../contexts/AuthContext', () => ({ useAuth: () => auth }));

function showLogin() {
  return render(
    <I18nProvider>
      <AuthPage />
    </I18nProvider>,
  );
}

describe('AuthPage', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    window.localStorage.clear();
  });

  afterEach(cleanup);

  it('puts the login form before the optional study preview in reading order', () => {
    showLogin();

    const signIn = screen.getByRole('button', { name: 'Đăng nhập' });
    const preview = screen.getByText('Bảng điểm & GPA', { exact: true });
    expect(signIn.compareDocumentPosition(preview) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('signs in and displays an accessible localized sign-in error', async () => {
    auth.signIn.mockRejectedValueOnce(new ApiError(401, 'signin_failed'));
    showLogin();

    const identifier = screen.getByLabelText('Tài khoản');
    const password = screen.getByLabelText('Mật khẩu', { exact: true });
    expect(identifier).toHaveAttribute('autocomplete', 'username');
    expect(password).toHaveAttribute('autocomplete', 'current-password');
    fireEvent.change(identifier, { target: { value: '23001234' } });
    fireEvent.change(password, { target: { value: 'test-only-password' } });
    fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Tài khoản hoặc mật khẩu chưa đúng');
    expect(auth.signIn).toHaveBeenCalledTimes(1);
    expect(auth.signIn).toHaveBeenCalledWith('23001234', 'test-only-password');
  });

  it('has one form without an account type choice', async () => {
    auth.signIn.mockResolvedValueOnce({ warning: null });
    showLogin();

    expect(screen.queryByRole('button', { name: 'Quản trị viên' })).toBeNull();
    fireEvent.change(screen.getByLabelText('Tài khoản'), { target: { value: 'admin@example.test' } });
    fireEvent.change(screen.getByLabelText('Mật khẩu', { exact: true }), {
      target: { value: 'test-only-password' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập' }));

    await waitFor(() => expect(auth.signIn).toHaveBeenCalledWith('admin@example.test', 'test-only-password'));
  });
});
