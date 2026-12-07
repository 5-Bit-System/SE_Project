import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

describe('App routing, theme, and i18n', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
  });

  it('renders clean login page without backend URL and supports VI/EN + Dark mode toggle', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ authenticated: false }),
      }),
    );

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText('Đăng nhập Sổ học tập')).toBeInTheDocument();
    });

    expect(screen.queryByText(/127\.0\.0\.1:8000/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/React · Vite/i)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'EN' }));
    expect(screen.getByText('Sign in to Study Notebook')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Dark/i }));
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark');
  });

  it('routes to StudentShell and renders SVG analytics charts when authenticated as student', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (url: string) => {
        if (url.endsWith('/auth/session')) {
          return {
            ok: true,
            status: 200,
            text: async () =>
              JSON.stringify({
                authenticated: true,
                csrf_token: 'csrf-123',
                account: {
                  account_id: '31197356-204d-4f09-81ac-757640789069',
                  role: 'student',
                  vnu_subject: '23001234',
                },
              }),
          };
        }
        if (url.includes('/me/course-status')) {
          return {
            ok: true,
            status: 200,
            text: async () =>
              JSON.stringify({
                status: 'ready',
                program_id: 'khmtt_7480113qtd_2022',
                program_name: 'Khoa học máy tính và thông tin',
                context_revision: 'rev-1',
                plan_basis: 'basis-1',
                courses: { completed: [], eligible: [], blocked: [] },
                progress: {
                  program_id: 'khmtt_7480113qtd_2022',
                  total: {
                    id: 'total',
                    name: 'Tổng',
                    earned_credits: 90,
                    required_credits: 130,
                    remaining_credits: 40,
                  },
                  blocks: [],
                  choice_groups: [],
                },
              }),
          };
        }
        if (url.includes('/me/academic-program')) {
          return {
            ok: true,
            status: 200,
            text: async () =>
              JSON.stringify({
                programs: [],
                cohorts: [67, 68],
                suggested_program_id: 'khmtt_7480113qtd_2022',
                program_candidates: ['khmtt_7480113qtd_2022'],
                suggested_cohort: 68,
                source_program: 'Khoa học máy tính và thông tin',
                source_cohort: 'K68',
                source_scope: 'scope-1',
                snapshot_digest: 'digest-1',
                policy_version: 'vnu-3626-2022',
                binding: null,
                resolved_binding: { program_id: 'khmtt_7480113qtd_2022', cohort: 68 },
              }),
          };
        }
        if (url.includes('/me/profile')) {
          return {
            ok: true,
            status: 200,
            text: async () =>
              JSON.stringify({
                subject: '23001234',
                profile: { name: 'Nguyen Van A', cohort: 'K68' },
                display_profile: { name: 'Nguyen Van A' },
                snapshot: {
                  attempts: [
                    {
                      code: 'MAT1093',
                      name: 'Đại số tuyến tính',
                      credits: 4,
                      term: 'HỌC KỲ 1 - 2023 - 2024',
                      grade10: 8.5,
                      grade4: 3.7,
                      letter: 'A',
                    },
                  ],
                  source_summary: [],
                },
              }),
          };
        }
        if (url.includes('/me/semester-plans')) {
          return { ok: true, status: 200, text: async () => JSON.stringify({ plans: [] }) };
        }
        return { ok: true, status: 200, text: async () => JSON.stringify([]) };
      }),
    );

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole('tablist', { name: 'Student Workspace' })).toBeInTheDocument();
    });
    await waitFor(() => {
      expect(screen.getByText('Dashboard học tập')).toBeInTheDocument();
      expect(screen.getByText('90/130 TC CTĐT')).toBeInTheDocument();
    });
    expect(
      screen.getByRole('img', {
        name: 'Điểm trung bình gia quyền theo tín chỉ từng học kỳ, thang 0 đến 10',
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('img', {
        name: 'Phân bố ký hiệu điểm nguồn theo lượt học',
      }),
    ).toBeInTheDocument();
    expect(screen.getAllByText('Nguyen Van A').length).toBeGreaterThan(0);
    expect(screen.queryByText('31197356-204d-4f09-81ac-757640789069')).not.toBeInTheDocument();

    // Mobile quick navigation bar has all 6 tabs and switches view cleanly
    const mobileNav = screen.getByRole('navigation', { name: 'Điều hướng nhanh' });
    const mobileButtons = within(mobileNav).getAllByRole('button');
    expect(mobileButtons).toHaveLength(6);
    fireEvent.click(within(mobileNav).getByRole('button', { name: 'Hồ sơ' }));
    await waitFor(() => {
      expect(screen.getByText('Hồ sơ học tập')).toBeInTheDocument();
    });
  });

  it('toggles mobile header controls menu cleanly', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ authenticated: false }),
      }),
    );

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText('Đăng nhập Sổ học tập')).toBeInTheDocument();
    });

    const toggle = screen.getByRole('button', { name: 'Mở menu' });
    const panel = document.getElementById('header-controls-panel');
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(panel?.className).not.toContain('is-open');

    fireEvent.click(toggle);
    expect(screen.getByRole('button', { name: 'Đóng menu' })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
    expect(panel?.className).toContain('is-open');
  });

  it('routes to AdminShell when authenticated as admin', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (url: string) => {
        if (url.endsWith('/auth/session')) {
          return {
            ok: true,
            status: 200,
            text: async () =>
              JSON.stringify({
                authenticated: true,
                csrf_token: 'csrf-admin',
                account: {
                  account_id: 'adm-1',
                  role: 'admin',
                  display_name: 'Admin HUS',
                },
              }),
          };
        }
        return {
          ok: true,
          status: 200,
          text: async () => JSON.stringify({ active_programs: 4 }),
        };
      }),
    );

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText('Tổng quan & Sức khỏe')).toBeInTheDocument();
    });
    expect(screen.getByText('Admin HUS')).toBeInTheDocument();
  });
});
