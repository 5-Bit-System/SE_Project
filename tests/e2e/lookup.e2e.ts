import { describe, test } from '@e2e-dev/web';
import { expect } from 'e2e';
import type { TestFixtures } from 'e2e';

type Screen = TestFixtures['screen'];

const majors = {
  cs: 'Khoa học máy tính và thông tin',
  ds: 'Khoa học dữ liệu',
  math: 'Toán học',
};
// RAG answers take a few seconds; answers written by the LLM take longer.
const answerTimeout = { timeout: 90_000 };

// Opens the lookup tab on a new conversation for the given major.
async function openLookup(screen: Screen, major: string): Promise<void> {
  await screen.getByRole('tab', /Tra cứu thông tin/).tap();
  await screen.getByRole('combobox', 'Ngành đang tra cứu').selectOption({ label: major });
  await screen.getByRole('button', '+ Đoạn chat mới').tap();
}

async function ask(screen: Screen, question: string): Promise<void> {
  await screen.getByRole('textbox', 'Câu hỏi của bạn').fill(question);
  await screen.getByRole('button', 'Gửi').tap();
}

describe('lookup tab (RAG)', { session: 'student', tags: ['rag'] }, () => {
  test.beforeEach(async ({ app }) => {
    await app.open('/');
  });

  test('answers the credits of a course named in the question', async ({ screen }) => {
    await openLookup(screen, majors.cs);

    await ask(screen, 'Giải tích 3 mấy tín chỉ?');

    await expect(screen.getByText(/MAT2503 — Giải tích 3 \(QD3568-2023\)/)).toBeVisible(answerTimeout);
    await expect(screen.getByText(/Số tín chỉ: 2 tín chỉ/)).toBeVisible();
  });

  test('names prerequisite courses next to their codes', async ({ screen }) => {
    await openLookup(screen, majors.cs);

    await ask(screen, 'Học máy cần học môn gì trước?');

    await expect(screen.getByText(/MAT2323 \(Xác suất - Thống kê\)/)).toBeVisible(answerTimeout);
  });

  test('keeps the course of the previous turn for a follow-up question', async ({ screen }) => {
    await openLookup(screen, majors.cs);
    await ask(screen, 'Giải tích 3 mấy tín chỉ?');
    await screen.getByText(/Số tín chỉ: 2 tín chỉ/).waitFor(answerTimeout);

    await ask(screen, 'môn đó có tiên quyết gì?');

    await expect(screen.getByText(/MAT2502 \(Giải tích 2\)/)).toBeVisible(answerTimeout);
  });

  test('adds up the minimum credits of the elective groups a question names', async ({ screen }) => {
    await openLookup(screen, majors.ds);

    await ask(screen, 'Bốn nhóm tự chọn từ V.2.1 đến V.2.4 yêu cầu tối thiểu tổng cộng bao nhiêu tín chỉ?');

    await expect(screen.getByText(/4 \+ 6 \+ 9 \+ 9 = 28 tín chỉ/)).toBeVisible(answerTimeout);
  });

  test('lists every foreign-language option of a group named by its title', async ({ screen }) => {
    await openLookup(screen, majors.math);

    await ask(screen, 'Ngoại ngữ B1 trong chương trình có những lựa chọn nào?');

    await expect(screen.getByText(/Danh sách học phần thuộc nhóm: I(?![IVX.])/)).toBeVisible(answerTimeout);
    await expect(screen.getByRole('listitem').filter({ hasText: / B1 \(5 tín chỉ; tự chọn\)$/ })).toHaveText([
      'FLF1107: Tiếng Anh B1 (5 tín chỉ; tự chọn)',
      'FLF1207: Tiếng Nga B1 (5 tín chỉ; tự chọn)',
      'FLF1307: Tiếng Pháp B1 (5 tín chỉ; tự chọn)',
      'FLF1407: Tiếng Trung Quốc B1 (5 tín chỉ; tự chọn)',
      'FLF1507: Tiếng Đức B1 (5 tín chỉ; tự chọn)',
      'FLF1607: Tiếng Nhật Bản B1 (5 tín chỉ; tự chọn)',
      'FLF1707: Tiếng Hàn Quốc B1 (5 tín chỉ; tự chọn)',
    ]);
  });

  test('says a course outside the program does not exist', async ({ screen }) => {
    await openLookup(screen, majors.cs);

    await ask(screen, 'Môn Học máy nâng cao có mã học phần gì, mấy tín chỉ?');

    await expect(screen.getByText('Không có môn này trong ngành và phiên bản đã chọn.')).toBeVisible(answerTimeout);
  });

  test('answers a program question with the AI assistant', async ({ screen }) => {
    await openLookup(screen, majors.cs);

    await ask(screen, 'Mục tiêu của chương trình đào tạo là gì?');

    await expect(screen.getByText('Trợ lý AI HUS')).toBeVisible(answerTimeout);
  });
});
