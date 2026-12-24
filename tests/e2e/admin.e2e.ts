import { randomUUID } from 'node:crypto';
import { describe, test } from '@e2e-dev/web';
import { expect, credentials } from 'e2e';
import type { TestFixtures } from 'e2e';

type Screen = TestFixtures['screen'];

const adminTabs = ['Tổng quan', 'Chương trình đào tạo', 'Kiểm duyệt tài liệu', 'Tài khoản', 'Nhật ký kiểm toán', 'Báo lỗi beta', 'Thông báo'];

async function submitAdminSignIn(screen: Screen, password: string | ReturnType<typeof credentials.user>['password']): Promise<void> {
  await screen.getByRole('button', 'Quản trị viên').tap();
  await screen.getByLabel('Tài khoản quản trị').fill(credentials.user('admin').username);
  await screen.getByLabel('Mật khẩu quản trị').fill(password);
  await screen.getByRole('button', 'Đăng nhập').tap();
}

// A beta report filed by the student through the API, so the admin test starts on its own data.
// shortcut: the app has no delete endpoint for reports; they live in the throwaway e2e database.
const reportTest = test.extend<{ report: { description: string } }>({
  report: async ({ app, request }, use) => {
    const token = process.env.E2E_STUDENT_SESSION;
    if (!token) throw new Error('E2E_STUDENT_SESSION is not set');
    const cookie = `study_app_session=${token}`;
    const session = await request.get(`${app.baseUrl}/auth/session`, { headers: { cookie } });
    const { csrf_token } = (await session.json()) as { csrf_token: string };
    const description = `E2E báo lỗi ${randomUUID()}`;
    const created = await request.post(`${app.baseUrl}/me/beta-feedback`, {
      json: { description, page: 'lookup', images: [] },
      headers: { cookie, 'x-csrf-token': csrf_token, origin: app.baseUrl },
    });
    expect(created.status).toBe(201);
    await use({ description });
  },
});

describe('admin', { tags: ['admin'] }, () => {
  test.beforeEach(async ({ app }) => {
    await app.open('/');
  });

  test('rejects a wrong administrator password', async ({ screen }) => {
    await submitAdminSignIn(screen, 'wrong-password-e2e');

    await expect(screen.getByText('Tài khoản hoặc mật khẩu quản trị chưa đúng.')).toBeVisible();
    await expect(screen.getByRole('tab', 'Báo lỗi beta')).toHaveCount(0);
  });

  test('signing out ends the administrator session', async ({ app, screen }) => {
    await submitAdminSignIn(screen, credentials.user('admin').password);
    await screen.getByRole('tab', 'Báo lỗi beta').waitFor();
    await screen.getByRole('button', 'Đăng xuất hệ thống').tap();
    await screen.getByRole('button', 'Quản trị viên').waitFor();

    await app.open('/');

    await expect(screen.getByRole('button', 'Quản trị viên')).toBeVisible();
    await expect(screen.getByRole('tab', 'Báo lỗi beta')).toHaveCount(0);
  });

  describe('signed in', { session: 'admin' }, () => {
    test('shows every admin section', async ({ screen }) => {
      await expect(screen.getByRole('tab')).toHaveText(adminTabs);
    });

    test('finds the student account by its VNU username', async ({ screen }) => {
      await screen.getByRole('tab', 'Tài khoản').tap();
      await screen.getByPlaceholder('Tìm tài khoản VNU, email hoặc tên…').fill('e2e-test');
      await screen.getByRole('button', 'Tìm kiếm').tap();

      await expect(screen.getByRole('row').filter({ hasText: 'e2e-test' })).toHaveCount(1);
      await expect(screen.getByRole('row').filter({ hasText: 'e2e-admin' })).toHaveCount(0);
    });

    reportTest('lists a beta report a student sent', async ({ screen, report }) => {
      await screen.getByRole('tab', 'Báo lỗi beta').tap();

      const row = screen.getByRole('button').filter({ hasText: report.description });
      await expect(row).toHaveCount(1);
      await expect(row).toContainText('Tra cứu thông tin');
    });
  });
});

describe('beta feedback', { session: 'student', tags: ['feedback'] }, () => {
  test('a student sends a report from the lookup page', async ({ app, screen }) => {
    const description = `E2E báo lỗi từ giao diện ${randomUUID()}`;
    await app.open('/');
    await screen.getByRole('tab', /Tra cứu thông tin/).tap();
    await screen.getByRole('button', 'Báo lỗi beta').tap();
    // The widget files the report against the page it was opened from.
    await screen.getByText('Trang gặp lỗi: Tra cứu thông tin').waitFor();
    await screen.getByRole('textbox', 'Mô tả lỗi').fill(description);

    await screen.getByRole('button', 'Gửi báo cáo').tap();

    await expect(screen.getByText('Đã gửi báo cáo', { exact: false })).toBeVisible();
  });
});
