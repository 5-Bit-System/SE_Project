import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import { I18nProvider } from '../contexts/I18nContext';
import { AuthPage } from '../features/auth/AuthPage';

const auth = vi.hoisted(() => ({
  account: null,
  authenticated: false,
  loginVnu: vi.fn(),
  loginAdmin: vi.fn(),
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

    const signIn = screen.getByRole('button', { name: 'Đăng nhập bằng cổng ĐHQGHN' });
    const preview = screen.getByText('Bảng điểm & GPA', { exact: true });
    expect(signIn.compareDocumentPosition(preview) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('uses the VNU flow and displays an accessible localized sign-in error', async () => {
    auth.loginVnu.mockRejectedValueOnce(new ApiError(401, 'identity_unverified'));
    showLogin();

    const identifier = screen.getByLabelText('Mã sinh viên / Tài khoản cổng đào tạo');
    const password = screen.getByLabelText('Mật khẩu', { exact: true });
    expect(identifier).toHaveAttribute('autocomplete', 'username');
    expect(password).toHaveAttribute('autocomplete', 'current-password');
    fireEvent.change(identifier, { target: { value: '23001234' } });
    fireEvent.change(password, { target: { value: 'test-only-password' } });
    fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập bằng cổng ĐHQGHN' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Sai tài khoản hoặc mật khẩu cổng đào tạo VNU.');
    expect(auth.loginVnu).toHaveBeenCalledTimes(1);
    expect(auth.loginVnu).toHaveBeenCalledWith('23001234', 'test-only-password');
    expect(auth.loginAdmin).not.toHaveBeenCalled();
  });

  it('switches to administrator login without using the VNU flow', async () => {
    auth.loginAdmin.mockResolvedValueOnce(undefined);
    showLogin();

    fireEvent.click(screen.getByRole('button', { name: 'Quản trị viên' }));
    fireEvent.change(screen.getByLabelText('Tên đăng nhập hoặc Email'), {
      target: { value: 'admin@example.test' },
    });
    fireEvent.change(screen.getByLabelText('Mật khẩu', { exact: true }), {
      target: { value: 'test-only-password' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập quản trị' }));

    await waitFor(() => expect(auth.loginAdmin).toHaveBeenCalledTimes(1));
    expect(auth.loginAdmin).toHaveBeenCalledWith('admin@example.test', 'test-only-password');
    expect(auth.loginVnu).not.toHaveBeenCalled();
  });
});
