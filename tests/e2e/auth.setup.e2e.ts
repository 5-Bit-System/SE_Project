import { test } from '@e2e-dev/web';
import { expect, credentials } from 'e2e';

// Student sign-in goes through the real VNU portal, so the local test database
// holds a pre-created student session; its token comes from the environment.
test.setup('sign in as student', { sessions: ['student'] }, async ({ app, browser, screen, session }) => {
  const token = process.env.E2E_STUDENT_SESSION;
  if (!token) throw new Error('E2E_STUDENT_SESSION is not set');
  await browser.setCookies([{ url: app.baseUrl, name: 'study_app_session', value: token, httpOnly: true }]);
  await app.open('/');

  await expect(screen.getByRole('tab', /Tra cứu thông tin/)).toBeVisible();
  await session.save('student');
});

test.setup('sign in as admin', { sessions: ['admin'] }, async ({ app, screen, session }) => {
  const admin = credentials.user('admin');
  await app.open('/');
  await screen.getByRole('button', 'Quản trị viên').tap();
  await screen.getByLabel('Tài khoản quản trị').fill(admin.username);
  await screen.getByLabel('Mật khẩu quản trị').fill(admin.password);
  await screen.getByRole('button', 'Đăng nhập').tap();

  await expect(screen.getByRole('tab', 'Báo lỗi beta')).toBeVisible();
  await session.save('admin');
});
