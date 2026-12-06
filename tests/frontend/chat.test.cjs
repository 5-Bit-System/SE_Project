const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const {
  citationURL,
  citationLabel,
  displayReply,
  generationInfo,
  escapeHtml,
  formatInlineMarkdown,
  renderSafeMarkdown,
  groupCitations,
} = require('../../app/static/hus-rag-demo.js');
const {
  citationURL: lookupCitationURL,
  citationSourcePageURL: lookupCitationSourcePageURL,
  isFollowUpCourseQuery,
  extractCourseCode,
  citedCourseCode,
  confirmedCourse,
  displayReply: displayLookupReply,
  groupCitations: groupLookupCitations,
  renderSafeMarkdown: renderLookupMarkdown,
  extractEvidenceIds,
  normalizeTurnContext,
  buildTurnContextFromResponse,
  buildRecentTurns,
  buildChatPayload,
  normalizeStoredMessage,
} = require('../../app/static/hus-lookup.js');
const origin = 'http://127.0.0.1:8000';
const sha = 'a'.repeat(64);
const pdf = page => ({evidence_kind:'pdf', availability:'available', document_sha256:sha,
  pdf_page:page, open_url:`/hus/sources/${sha}?page=${page}#page=${page}`});

test('web citation opens only its original safe HTTP URL', () => {
  const c = {evidence_kind:'web', source_url:'https://example.test/source', open_url:'https://example.test/source'};
  assert.equal(citationURL(c, origin), c.source_url);
  for (const url of ['javascript:alert(1)', 'https://user:password@example.test/source', 'https://other.test/source']) {
    assert.equal(citationURL({...c, open_url:url}, origin), null);
  }
});

test('PDF links bind the served source hash and physical page', () => {
  assert.equal(citationURL(pdf(13), origin), origin + pdf(13).open_url);
  assert.equal(citationURL({...pdf(13), document_sha256:'b'.repeat(64)}, origin), null);
  assert.equal(citationURL({...pdf(13), pdf_page:12}, origin), null);
  assert.equal(citationURL({...pdf(13), open_url:'https://other.test/source.pdf'}, origin), null);
});

test('AI evidence retains its label without a source URL', () => {
  for (const evidence_kind of ['ai', 'pdf']) {
    const c = {...pdf(13), evidence_kind, content_origin:'generated', display_label:'source'};
    assert.equal(citationLabel(c), 'kiến thức AI');
    assert.equal(citationURL(c, origin), null);
  }
});

test('same PDF on two pages retains distinct link identities', () => {
  assert.notEqual(citationURL(pdf(13), origin), citationURL(pdf(12), origin));
  assert.equal(citationURL({...pdf(13), open_url:`/hus/sources/${sha}?page=13#page=12`}, origin), null);
});

test('missing files have no fake open target, and DOCX stays a file', () => {
  assert.equal(citationURL({...pdf(1), availability:'missing'}, origin), null);
  const doc = {evidence_kind:'file', availability:'available', document_sha256:sha,
    display_label:'Source.docx', open_url:`/hus/sources/${sha}`};
  assert.equal(citationLabel(doc), 'Source.docx');
  assert.equal(citationURL(doc, origin), origin + doc.open_url);
});

test('escapeHtml sanitizes XSS characters and handles edge cases', () => {
  assert.equal(escapeHtml("<script>alert('xss')</script>"), '&lt;script&gt;alert(&#39;xss&#39;)&lt;/script&gt;');
  assert.equal(escapeHtml('<img src=x onerror="alert(1)">'), '&lt;img src=x onerror=&quot;alert(1)&quot;&gt;');
  assert.equal(escapeHtml('Tom & Jerry'), 'Tom &amp; Jerry');
  assert.equal(escapeHtml(null), '');
  assert.equal(escapeHtml(undefined), '');
  assert.equal(escapeHtml(123), '123');
});

test('formatInlineMarkdown transforms bold, citations, and code while preserving XSS safety', () => {
  const input = '**Mã học phần:** `MAT3507` và nội dung [1] [2].';
  const output = formatInlineMarkdown(input);
  assert.equal(
    output,
    '<strong>Mã học phần:</strong> <code class="rag-inline-code">MAT3507</code> và nội dung <span class="rag-inline-cite" title="Trích dẫn nguồn [1]">[1]</span> <span class="rag-inline-cite" title="Trích dẫn nguồn [2]">[2]</span>.'
  );

  // XSS attack within markdown formatting
  const xss = '**<script>alert(1)</script>** `x="1" & y="2"` [3]';
  const safeOutput = formatInlineMarkdown(xss);
  assert.ok(!safeOutput.includes('<script>'));
  assert.ok(safeOutput.includes('<strong>&lt;script&gt;alert(1)&lt;/script&gt;</strong>'));
  assert.ok(safeOutput.includes('&quot;1&quot; &amp; y=&quot;2&quot;'));
  assert.ok(safeOutput.includes('title="Trích dẫn nguồn [3]"'));
});

test('renderSafeMarkdown parses course cards, headings, lists, and paragraphs', () => {
  const markdown = [
    '### Phần 1: Thông tin học phần',
    '- Mã học phần: MAT3507 [1]',
    '- Tên học phần: Cơ sở dữ liệu',
    '- Số tín chỉ: 4',
    '',
    '### Phần 2: Tổng quan môn học',
    'Môn học này là môn nền tảng.',
    '- Khái niệm cơ bản',
    '- Chuẩn hóa dữ liệu [2]',
  ].join('\n');

  const container = {
    children: [],
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  };

  renderSafeMarkdown(markdown, container);

  // 1. First element is .rag-course-card
  const card = container.children[0];
  assert.equal(card.className, 'rag-course-card');
  assert.equal(card.children[0].className, 'rag-course-card-header');
  assert.ok(card.children[0].innerHTML.includes('Thông tin học phần'));

  // Course card list
  const cardList = card.children[1];
  assert.equal(cardList.className, 'rag-course-card-list');
  assert.equal(cardList.children.length, 3);
  assert.ok(cardList.children[0].innerHTML.includes('class="rag-inline-cite"'));

  // 2. Second element is .rag-heading
  const heading = container.children[1];
  assert.equal(heading.className, 'rag-heading');
  assert.ok(heading.innerHTML.includes('Phần 2: Tổng quan môn học'));

  // 3. Third element is paragraph
  const para = container.children[2];
  assert.equal(para.className, 'rag-para');
  assert.equal(para.innerHTML, 'Môn học này là môn nền tảng.');

  // 4. Fourth element is content list outside card
  const contentList = container.children[3];
  assert.equal(contentList.className, 'rag-content-list');
  assert.equal(contentList.children.length, 2);
  assert.ok(contentList.children[1].innerHTML.includes('title="Trích dẫn nguồn [2]"'));
});

test('renderSafeMarkdown closes course card when followed directly by narrative paragraph', () => {
  const markdown = [
    '### Thông tin học phần',
    '- **Mã học phần:** FLF1107 [1]',
    '- **Tên học phần:** Tiếng Anh B1 [1]',
    '- **Số tín chỉ:** 5 [1]',
    '',
    'Nội dung môn Tiếng Anh B1 tập trung vào kỹ năng giao tiếp.',
    '',
    'Bên cạnh đó, các mục tiêu tham khảo giúp sinh viên tự tin hơn.',
  ].join('\n');

  const container = {
    children: [],
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  };

  renderSafeMarkdown(markdown, container);

  // 1. First element is .rag-course-card
  const card = container.children[0];
  assert.equal(card.className, 'rag-course-card');
  assert.equal(card.children[0].className, 'rag-course-card-header');
  assert.ok(card.children[0].innerHTML.includes('Thông tin học phần'));

  const cardList = card.children[1];
  assert.equal(cardList.className, 'rag-course-card-list');
  assert.equal(cardList.children.length, 3);
  // Course card must NOT contain narrative paragraphs
  assert.equal(card.children.length, 2);

  // 2. Second element is paragraph in container outside card
  const para1 = container.children[1];
  assert.equal(para1.className, 'rag-para');
  assert.ok(para1.innerHTML.includes('Nội dung môn Tiếng Anh B1'));

  // 3. Third element is second paragraph
  const para2 = container.children[2];
  assert.equal(para2.className, 'rag-para');
  assert.ok(para2.innerHTML.includes('Bên cạnh đó'));
});

test('groupCitations deduplicates citations with same URL and groups citation IDs', () => {
  const origin = 'http://127.0.0.1:8000';
  const c1 = {evidence_kind:'web', source_url:'https://example.test/source1', open_url:'https://example.test/source1', citation_id:'3'};
  const c2 = {evidence_kind:'web', source_url:'https://example.test/source1', open_url:'https://example.test/source1', citation_id:'4'};
  const c3 = {evidence_kind:'web', source_url:'https://example.test/source1', open_url:'https://example.test/source1', citation_id:'5'};
  const c4 = {evidence_kind:'web', source_url:'https://example.test/source2', open_url:'https://example.test/source2', citation_id:'6'};

  const grouped = groupCitations([c1, c2, c3, c4], origin);
  assert.equal(grouped.length, 2);
  assert.equal(grouped[0].citation_id, '3, 4, 5');
  assert.deepEqual(grouped[0].citation_ids, ['3', '4', '5']);
  assert.equal(grouped[1].citation_id, '6');
});

test('groupCitations keeps PDF citations on different pages separate while merging same page', () => {
  const origin = 'http://127.0.0.1:8000';
  const sha = 'a'.repeat(64);
  const pdf1 = {evidence_kind:'pdf', availability:'available', document_sha256:sha, pdf_page:10, open_url:`/hus/sources/${sha}?page=10#page=10`, citation_id:'1'};
  const pdf2 = {evidence_kind:'pdf', availability:'available', document_sha256:sha, pdf_page:12, open_url:`/hus/sources/${sha}?page=12#page=12`, citation_id:'2'};
  const pdf3 = {evidence_kind:'pdf', availability:'available', document_sha256:sha, pdf_page:10, open_url:`/hus/sources/${sha}?page=10#page=10`, citation_id:'3'};

  const grouped = groupCitations([pdf1, pdf2, pdf3], origin);
  assert.equal(grouped.length, 2);
  assert.equal(grouped[0].citation_id, '1, 3');
  assert.equal(grouped[0].pdf_page, 10);
  assert.equal(grouped[1].citation_id, '2');
  assert.equal(grouped[1].pdf_page, 12);
});

test('isFollowUpCourseQuery detects follow-up course pronouns and rejects specific/major queries', () => {
  assert.equal(isFollowUpCourseQuery('môn đó có mấy tín chỉ'), true);
  assert.equal(isFollowUpCourseQuery('học phần này học kỳ mấy'), true);
  assert.equal(isFollowUpCourseQuery('môn này có tiên quyết không'), true);
  assert.equal(isFollowUpCourseQuery('môn đó học như thế nào'), true);
  assert.equal(isFollowUpCourseQuery('môn đấy có khó không'), true);
  assert.equal(isFollowUpCourseQuery('môn này có khó k'), true);
  assert.equal(isFollowUpCourseQuery('Có khó ko?'), true);
  // Negative cases: contains specific course code or name
  assert.equal(isFollowUpCourseQuery('môn MAT1041 có mấy tín chỉ'), false);
  assert.equal(isFollowUpCourseQuery('môn này hay mat1041 khó hơn?'), false);
  assert.equal(isFollowUpCourseQuery('môn Giải tích 1 có mấy tín chỉ'), false);
  assert.equal(isFollowUpCourseQuery('giới thiệu ngành khoa học dữ liệu'), false);
  assert.equal(isFollowUpCourseQuery('tổng tín chỉ chương trình'), false);
  assert.equal(isFollowUpCourseQuery(''), false);
  assert.equal(isFollowUpCourseQuery(null), false);
});

test('extractCourseCode extracts uppercase course codes from reply and facts', () => {
  assert.equal(extractCourseCode('CME1000 — Giáo dục quốc phòng'), 'CME1000');
  assert.equal(extractCourseCode('Môn học MAT3507 (Lập trình nâng cao)'), 'MAT3507');
  assert.equal(extractCourseCode('Không có mã môn ở đây'), null);
  assert.equal(extractCourseCode(null), null);
});

test('F1 shows content and reference markers without repeated source information', () => {
  const warning = 'Nguồn được duyệt trên Markdown; chưa đối chiếu PDF/DOCX gốc.';
  const notice = 'Chỉ mô tả theo nguồn đã lưu; chưa xác minh hiệu lực hiện tại.';
  const reply = [warning, notice, '## 4. Nghề nghiệp [1]\n- Nếu đủ điều kiện, có thể giảng dạy. [1]',
    'Nguồn [1]: Khoa Toán', 'Xem ký hiệu [99].'].join('\n\n');
  const answer = {status: 'answered', dataset: 'f1', warnings: [warning, notice],
    citations: [{citation_id: '1', evidence_kind: 'web'}]};
  assert.equal(displayReply(reply, answer),
    '4. Nghề nghiệp [1]\n- Nếu đủ điều kiện, có thể giảng dạy. [1]\n\nXem ký hiệu [99].');
});

test('F2 uses the direct answer and keeps meaningful prerequisite uncertainty', () => {
  const warning = 'Trạng thái: verified theo sign-off cấp dự án đã ghi trong nguồn; không phải chứng nhận của trường.';
  const uncertainty = 'Có mâu thuẫn điều kiện tiên quyết giữa các dòng nguồn; chưa kết luận điều kiện đúng.';
  const text = 'MAT1202 — Lập trình hướng đối tượng\nĐiều kiện tiên quyết theo dòng nguồn: chưa rõ.';
  const canonical = [text, warning, uncertainty, 'Nguồn [1]: Khung chương trình'].join('\n\n');
  const rewrite = 'Thông tin theo nguồn đã chọn:\n\n' + canonical;
  const answer = {status: 'answered', dataset: 'f2', reply: canonical, warnings: [warning, uncertainty],
    citations: [{...pdf(10), citation_id: '1'}]};
  assert.equal(displayReply(rewrite, answer), text + '\n\n' + uncertainty);
  assert.equal(answer.reply, canonical);
});

test('an answer without sources keeps its actual reply', () => {
  const reply = 'Chưa tìm thấy môn này trong ngành đã chọn.';
  assert.equal(displayReply(reply, {status: 'no_information', citations: []}), reply);
  assert.equal(displayReply('Xin chào!', null), 'Xin chào!');
});

function answer(generation, status = 'answered') {
  return {mode: 'hus_rag', hus_answer: {status}, generation};
}

test('default and non-answer replies have no generation badge', () => {
  assert.equal(generationInfo(answer(undefined), false), null);
  assert.equal(generationInfo(answer({used: false, fallback_reason: 'not_answered'}, 'no_information'), true), null);
  assert.equal(generationInfo(answer({used: false}, 'needs_clarification'), true), null);
  assert.equal(generationInfo({mode: 'basic_chat', generation: {used: false}}, true), null);
});

test('AI badge requires actual use, answered RAG and explicit request consent', () => {
  const used = answer({used: true, model: 'actual-model', fallback_reason: null});
  assert.equal(generationInfo(used, true).kind, 'used');
  assert.equal(generationInfo(used, true).label, 'AI diễn đạt từ nguồn');
  assert.throws(() => generationInfo(used, false));
  assert.throws(() => generationInfo({...used, mode: 'basic_chat'}, true));
  assert.throws(() => generationInfo(answer(used.generation, 'no_information'), true));
  assert.throws(() => generationInfo(answer({used: true, model: ''}), true));
  assert.throws(() => generationInfo(answer({used: true, model: 'm', fallback_reason: 'timeout'}), true));
  assert.throws(() => generationInfo(answer({used: 'true'}), true));
});

test('requested canonical fallbacks use stable, safe human messages', () => {
  const cases = [
    [{used: false, fallback_reason: 'busy'}, /bận/],
    [{used: false, fallback_reason: 'timeout'}, /thời gian/],
    [{used: false, fallback_reason: 'http_error', http_status: 429}, /hạn mức/],
    [{used: false, fallback_reason: 'http_error', http_status: 503}, /tạm thời/],
    [{used: false, fallback_reason: 'prompt_budget'}, /giới hạn/],
    [{used: false, fallback_reason: 'output_budget'}, /giới hạn/],
    [{used: false, fallback_reason: 'invalid_output'}, /kiểm tra/],
    [{used: false, fallback_reason: '<private-body-key>'}, /sẵn sàng/],
    [undefined, /sẵn sàng/],
  ];
  for (const [metadata, note] of cases) {
    const info = generationInfo(answer(metadata), true);
    assert.equal(info.kind, 'fallback');
    assert.equal(info.label, 'Bản trích nguồn');
    assert.match(info.note, note);
    assert.doesNotMatch(JSON.stringify(info), /private-body-key/);
  }
});

test('groupCitations preserves distinct source editions and review states on a shared URL', () => {
  const first = {
    citation_id: '1',
    evidence_kind: 'web',
    source_id: 'shared',
    source_url: 'https://example.test/source',
    open_url: 'https://example.test/source',
    review_status: 'reviewed',
    metadata: {scope: {curriculum_version: '2023', program_variant: 'standard'}},
  };
  const otherEdition = {
    ...first,
    citation_id: '2',
    metadata: {scope: {...first.metadata.scope, curriculum_version: '2024'}},
  };
  const otherReview = {...first, citation_id: '3', review_status: 'unreviewed'};
  for (const group of [groupCitations, groupLookupCitations]) {
    assert.deepEqual(
      group([first, otherEdition, otherReview], origin).map(citation => citation.citation_id),
      ['1', '2', '3'],
    );
  }
});

test('Workspace keeps inline source markers and lists a repeated source only in its card', () => {
  const source = {
    citation_id: '1', evidence_kind: 'web', source_id: 'curriculum',
    source_url: 'https://example.test/program', open_url: 'https://example.test/program',
  };
  const second = {...source, citation_id: '2'};
  const main = 'Nhóm I [1]\n\nNhóm II [2]';
  const reply = main + '\n\nNguồn [1]: Bản chép\n\nNguồn [2]: Bản chép';
  assert.equal(displayLookupReply(reply, [source, second]), main);
  assert.equal(displayLookupReply(reply, []), reply);
  assert.equal(displayLookupReply(reply + '\nNguồn [9]: Nguồn khác', [source, second]),
    reply + '\nNguồn [9]: Nguồn khác');
  assert.equal(groupLookupCitations([source, second], origin)[0].citation_id, '1, 2');
});

test('hus-lookup blocks canonical_f2 github.com web citation URLs from rendering an anchor link', () => {
  const blocked = {
    dataset: 'f2',
    source_id: 'canonical_f2',
    evidence_kind: 'web',
    source_url: 'https://github.com/org/repo/blob/main/curriculum.json',
    open_url: 'https://github.com/org/repo/blob/main/curriculum.json',
  };
  assert.equal(lookupCitationURL(blocked, origin), null);
  const nonCanonical = {...blocked, source_id: 'other_source'};
  assert.equal(lookupCitationURL(nonCanonical, origin), nonCanonical.source_url);
});

test('hus-lookup allows valid mim.hus.vnu.edu.vn /vi/{slug} source_page_url alongside a PDF link', () => {
  for (const slug of ['/vi/toanhoc', '/vi/toantin', '/vi/khmt-tt', '/vi/khoa-hoc-du-lieu']) {
    const pageUrl = `https://mim.hus.vnu.edu.vn${slug}`;
    const citation = {
      ...pdf(5),
      metadata: {source_page_url: pageUrl},
    };
    assert.equal(lookupCitationURL(citation, origin), origin + citation.open_url);
    assert.equal(lookupCitationSourcePageURL(citation, origin), pageUrl);
  }
  const duplicateWeb = {
    evidence_kind: 'web',
    source_url: 'https://mim.hus.vnu.edu.vn/vi/toanhoc',
    open_url: 'https://mim.hus.vnu.edu.vn/vi/toanhoc',
    metadata: {source_page_url: 'https://mim.hus.vnu.edu.vn/vi/toanhoc'},
  };
  assert.equal(lookupCitationSourcePageURL(duplicateWeb, origin), null);
});

test('hus-lookup rejects invalid or untrusted source_page_url values', () => {
  const invalidUrls = [
    'https://evil.example/vi/toanhoc',
    'https://mim.hus.vnu.edu.vn.evil.test/vi/toanhoc',
    'https://mim.hus.vnu.edu.vn/vi/toanhoc?ref=1',
    'https://mim.hus.vnu.edu.vn/vi/toanhoc#section',
    'https://mim.hus.vnu.edu.vn/vi/../vi/toanhoc',
    'https://mim.hus.vnu.edu.vn/vi/unknown-slug',
    'https://user@mim.hus.vnu.edu.vn/vi/toanhoc',
    'https://mim.hus.vnu.edu.vn:8443/vi/toanhoc',
    'javascript:alert(1)',
    'https://mim.hus.vnu.edu.vn/vi/toanhoc\\foo',
  ];
  for (const bad of invalidUrls) {
    assert.equal(lookupCitationSourcePageURL({...pdf(5), metadata: {source_page_url: bad}}, origin), null);
  }
  const aiCitation = {
    evidence_kind: 'ai',
    content_origin: 'generated',
    metadata: {source_page_url: 'https://mim.hus.vnu.edu.vn/vi/toanhoc'},
  };
  assert.equal(lookupCitationSourcePageURL(aiCitation, origin), null);
});

test('hus-lookup displayReply strips verified audit boilerplate, collapses blank lines, and keeps non-verified warnings', () => {
  const reply = [
    'Nguồn được duyệt trên Markdown; chưa đối chiếu PDF/DOCX gốc.',
    'Chỉ mô tả theo nguồn đã lưu; chưa xác minh hiệu lực hiện tại.',
    'Trạng thái: verified theo sign-off cấp dự án đã ghi trong nguồn; không phải chứng nhận của trường.',
    'Trạng thái xác minh: verified (2026-11-11)',
    'Trạng thái review: VERIFIED theo biên bản',
    '',
    'MAT2400 — Đại số tuyến tính',
    'Số tín chỉ: 5 [1]',
    '',
    'Chỉ mô tả theo nguồn; không kết luận đủ điều kiện tốt nghiệp hoặc đăng ký học phần.',
    'Các nhóm cha/con và số liệu khác nhau được giữ riêng; không cộng hoặc tự sửa số liệu.',
    'Các nhóm cha/con và số liệu mâu thuẫn được giữ riêng; không cộng hoặc tự sửa số liệu.',
    '',
    'Trạng thái xác minh: draft — chưa duyệt chính thức.',
    'Trạng thái review: unverified',
    'Trạng thái xác minh: needs_review',
    '',
    'Nguồn [1]: Khung chương trình',
  ].join('\n');

  const expected = [
    'MAT2400 — Đại số tuyến tính',
    'Số tín chỉ: 5 [1]',
    '',
    'Trạng thái xác minh: draft — chưa duyệt chính thức.',
    'Trạng thái review: unverified',
    'Trạng thái xác minh: needs_review',
  ].join('\n');

  assert.equal(displayLookupReply(reply, [{citation_id: '1'}]), expected);
  // Also strips boilerplate for saved history without citations
  assert.equal(
    displayLookupReply(
      'Nguồn được duyệt trên Markdown; chưa đối chiếu PDF/DOCX gốc.\n\n\nNội dung chính.',
      []
    ),
    'Nội dung chính.'
  );
});

test('hus-lookup renderSafeMarkdown preserves soft line breaks with <br> and escapes HTML', () => {
  const container = {
    children: [],
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  };
  renderLookupMarkdown('MAT2400 — Đại số tuyến tính\nSố tín chỉ: 5 <script>alert(1)</script>', container);
  assert.equal(container.children.length, 1);
  assert.equal(container.children[0].className, 'rag-para');
  assert.equal(
    container.children[0].innerHTML,
    'MAT2400 — Đại số tuyến tính<br>Số tín chỉ: 5 &lt;script&gt;alert(1)&lt;/script&gt;'
  );
});

test('hus-lookup renderSafeMarkdown renders heading levels #..#### as H2..H5 and preserves course cards', () => {
  const container = {
    children: [],
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  };
  renderLookupMarkdown([
    '# Tổng quan chương trình',
    '## Khối kiến thức',
    '### Chi tiết nhóm',
    '#### Ghi chú bổ sung',
    '### Phần 1: Thông tin học phần',
    '- Mã học phần: MAT2400',
  ].join('\n'), container);

  assert.equal(container.children.length, 5);
  assert.equal(container.children[0].tagName, 'H2');
  assert.equal(container.children[0].className, 'rag-heading rag-heading-1');
  assert.equal(container.children[0].innerHTML, 'Tổng quan chương trình');

  assert.equal(container.children[1].tagName, 'H3');
  assert.equal(container.children[1].className, 'rag-heading rag-heading-2');

  assert.equal(container.children[2].tagName, 'H4');
  assert.equal(container.children[2].className, 'rag-heading rag-heading-3');

  assert.equal(container.children[3].tagName, 'H5');
  assert.equal(container.children[3].className, 'rag-heading rag-heading-4');

  const card = container.children[4];
  assert.equal(card.className, 'rag-course-card');
  assert.equal(card.children[0].className, 'rag-course-card-header');
  assert.equal(card.children[1].className, 'rag-course-card-list');
  assert.equal(card.children[1].children.length, 1);
});

test('hus-lookup renderSafeMarkdown renders curriculum group hierarchy, credit chips, source notes, and closes on unrelated paragraph', () => {
  const container = {
    children: [],
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  };
  renderLookupMarkdown([
    'Nhóm II — Khối kiến thức theo lĩnh vực',
    'Số tín chỉ: 15.',
    '',
    'Nhóm V.1 — Kiến thức cơ sở ngành',
    '',
    'Tín chỉ tối thiểu nếu chọn: 5. Tín chỉ được liệt kê: 13.',
    'Ghi chú nguồn: Trích từ QĐ3569 [1]',
    '',
    'Nhóm V.2.1 — Tự chọn định hướng ứng dụng',
    'Tín chỉ được liệt kê: 9.',
    '',
    'Đoạn văn không liên quan đóng nhóm hiện tại.',
    'Số tín chỉ: 120',
  ].join('\n'), container);

  assert.equal(container.children.length, 4);

  const g1 = container.children[0];
  assert.equal(g1.className, 'rag-group-item rag-group-level-1');
  assert.equal(g1.children[0].className, 'rag-group-title');
  assert.equal(
    g1.children[0].innerHTML,
    '<span class="rag-group-key">Nhóm II</span> <span class="rag-group-sep">—</span> <span class="rag-group-name">Khối kiến thức theo lĩnh vực</span>'
  );
  assert.equal(g1.children[1].className, 'rag-group-details');
  assert.equal(g1.children[1].children[0].className, 'rag-group-meta');
  assert.equal(g1.children[1].children[0].children.length, 1);
  assert.equal(g1.children[1].children[0].children[0].className, 'rag-group-chip');
  assert.equal(
    g1.children[1].children[0].children[0].innerHTML,
    '<span class="rag-group-chip-label">Số tín chỉ:</span> <strong class="rag-group-chip-value">15</strong>'
  );

  const g2 = container.children[1];
  assert.equal(g2.className, 'rag-group-item rag-group-level-2');
  assert.equal(g2.children[1].className, 'rag-group-details');
  const g2Meta = g2.children[1].children[0];
  assert.equal(g2Meta.className, 'rag-group-meta');
  assert.equal(g2Meta.children.length, 2);
  assert.equal(
    g2Meta.children[0].innerHTML,
    '<span class="rag-group-chip-label">Tín chỉ tối thiểu nếu chọn:</span> <strong class="rag-group-chip-value">5</strong>'
  );
  assert.equal(
    g2Meta.children[1].innerHTML,
    '<span class="rag-group-chip-label">Tín chỉ được liệt kê:</span> <strong class="rag-group-chip-value">13</strong>'
  );
  const g2Note = g2.children[1].children[1];
  assert.equal(g2Note.className, 'rag-group-note');
  assert.match(g2Note.innerHTML, /^Ghi chú nguồn: Trích từ QĐ3569 <span class="rag-inline-cite"/);

  const g3 = container.children[2];
  assert.equal(g3.className, 'rag-group-item rag-group-level-3');
  assert.equal(g3.children[1].children[0].children.length, 1);

  const para = container.children[3];
  assert.equal(para.tagName, 'P');
  assert.equal(para.className, 'rag-para');
  assert.equal(para.innerHTML, 'Đoạn văn không liên quan đóng nhóm hiện tại.<br>Số tín chỉ: 120');
});

test('hus-lookup renderSafeMarkdown renders nested unordered bullets and ordered lists', () => {
  const container = {
    children: [],
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  };
  renderLookupMarkdown([
    '- Mục cấp 0',
    '  - Mục cấp 1',
    '    - Mục cấp 2',
    '1. Bước một',
    '2. Bước hai',
    '  3. Bước lồng cấp 1',
  ].join('\n'), container);

  assert.equal(container.children.length, 2);

  const ul = container.children[0];
  assert.equal(ul.tagName, 'UL');
  assert.equal(ul.className, 'rag-content-list');
  assert.equal(ul.children.length, 3);
  assert.equal(ul.children[0].className, '');
  assert.equal(ul.children[0].innerHTML, 'Mục cấp 0');
  assert.equal(ul.children[1].className, 'rag-list-indent-1');
  assert.equal(ul.children[1].innerHTML, 'Mục cấp 1');
  assert.equal(ul.children[2].className, 'rag-list-indent-2');
  assert.equal(ul.children[2].innerHTML, 'Mục cấp 2');

  const ol = container.children[1];
  assert.equal(ol.tagName, 'OL');
  assert.equal(ol.className, 'rag-ordered-list');
  assert.equal(ol.children.length, 3);
  assert.equal(ol.children[0].className, '');
  assert.equal(ol.children[0].innerHTML, 'Bước một');
  assert.equal(ol.children[1].className, '');
  assert.equal(ol.children[1].innerHTML, 'Bước hai');
  assert.equal(ol.children[2].className, 'rag-list-indent-1');
  assert.equal(ol.children[2].innerHTML, 'Bước lồng cấp 1');
});

test('hus-lookup renderSafeMarkdown escapes XSS in headings, groups, credit metadata, notes, and lists', () => {
  const container = {
    children: [],
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  };
  renderLookupMarkdown([
    '## <img src=x onerror=alert(1)>',
    'Nhóm V.1 — <script>alert("title")</script>',
    'Số tín chỉ: <svg onload=alert(2)>.',
    'Ghi chú nguồn: <a href="javascript:alert(3)">x</a>',
    '- <b onmouseover=alert(4)>item</b>',
    '1. <iframe src="evil"></iframe>',
  ].join('\n'), container);

  const serialize = (node) => [node.innerHTML || '', ...(node.children || []).map(serialize)].join('\n');
  const html = serialize(container);

  assert.doesNotMatch(html, /<(?:img|script|svg|a|b|iframe)\b/i);
  assert.match(html, /&lt;img src=x onerror=alert\(1\)&gt;/);
  assert.match(html, /&lt;script&gt;alert\(&quot;title&quot;\)&lt;\/script&gt;/);
  assert.match(html, /&lt;svg onload=alert\(2\)&gt;/);
  assert.match(html, /&lt;a href=&quot;javascript:alert\(3\)&quot;&gt;x&lt;\/a&gt;/);
  assert.match(html, /&lt;b onmouseover=alert\(4\)&gt;item&lt;\/b&gt;/);
  assert.match(html, /&lt;iframe src=&quot;evil&quot;&gt;&lt;\/iframe&gt;/);
});

test('extractEvidenceIds keeps only stable metadata.chunk_id, deduplicates, and caps at 6', () => {
  const citations = [
    {citation_id: '1', source_id: 'src1', quote: 'secret quote', open_url: '/hus/sources/' + sha,
      metadata: {chunk_id: 'f1:data_science:c1'}},
    {citation_id: '2', metadata: {chunk_id: 'f3_1'}}, // per-request id ignored
    {citation_id: '3', metadata: {chunk_id: 'f1:data_science:c1'}}, // duplicate
    {citation_id: '4', metadata: {chunk_id: 'has space'}}, // invalid whitespace
    {citation_id: '5', metadata: {}}, // no chunk_id -> must not fall back to citation_id
    {citation_id: '6', evidence_kind: 'ai', content_origin: 'generated',
      metadata: {chunk_id: 'f3:data_science:MAT3507:content'}},
    {citation_id: '7', metadata: {chunk_id: 'f1:data_science:c3'}},
    {citation_id: '8', metadata: {chunk_id: 'f1:data_science:c4'}},
    {citation_id: '9', metadata: {chunk_id: 'f1:data_science:c5'}},
    {citation_id: '10', metadata: {chunk_id: 'f1:data_science:c6'}},
    {citation_id: '11', metadata: {chunk_id: 'f1:data_science:c7'}}, // capped
  ];
  assert.deepEqual(extractEvidenceIds(citations), [
    'f1:data_science:c1',
    'f3:data_science:MAT3507:content',
    'f1:data_science:c3',
    'f1:data_science:c4',
    'f1:data_science:c5',
    'f1:data_science:c6',
  ]);
});

test('buildTurnContextFromResponse binds scope, keeps selected curriculum version for F1, and handles clarifications/resets', () => {
  const scope = {major: 'data_science', version: 'QD3569-2023', release_id: 'rel-2026'};

  // F1 source edition differs from curriculum version -> stores selected curriculum version, course_code=null
  const f1Ctx = buildTurnContextFromResponse({
    mode: 'hus_rag',
    reply: 'Ngành Khoa học dữ liệu...',
    hus_answer: {
      status: 'answered',
      major: 'data_science',
      version: '2015',
      dataset: 'f1',
      release_id: 'rel-2026',
      facts: {course_code: 'MAT3507'},
      citations: [{citation_id: '1', metadata: {chunk_id: 'f1:ds:careers'}}],
    },
  }, scope);
  assert.deepEqual(f1Ctx, {
    major: 'data_science',
    version: 'QD3569-2023',
    release_id: 'rel-2026',
    dataset: 'f1',
    course_code: null,
    evidence_ids: ['f1:ds:careers'],
  });

  // Clarification with dataset: null is accepted
  const clarifyCtx = buildTurnContextFromResponse({
    mode: 'hus_rag',
    reply: 'Bạn muốn hỏi nguồn nào?',
    hus_answer: {
      status: 'needs_clarification',
      major: 'data_science',
      dataset: null,
      release_id: 'rel-2026',
      citations: [],
    },
  }, scope);
  assert.equal(clarifyCtx.dataset, null);
  assert.equal(clarifyCtx.course_code, null);

  // resetCourse clears course_code even on F2
  const resetCtx = buildTurnContextFromResponse({
    mode: 'hus_rag',
    reply: 'So sánh 2 môn',
    hus_answer: {
      status: 'answered',
      major: 'data_science',
      version: 'QD3569-2023',
      dataset: 'f2',
      release_id: 'rel-2026',
      facts: {course_code: 'MAT3507'},
      citations: [],
    },
  }, scope, {resetCourse: true});
  assert.equal(resetCtx.course_code, null);

  const multipleCtx = buildTurnContextFromResponse({
    mode: 'hus_rag',
    reply: 'So sánh MAT3507 và MAT3533.',
    hus_answer: {
      status: 'answered',
      major: 'data_science',
      version: 'QD3569-2023',
      dataset: 'f2',
      release_id: 'rel-2026',
      facts: {course_code: 'MAT3507', used_course_codes: ['MAT3507', 'MAT3533']},
      citations: [{metadata: {course_code: 'MAT3507'}}],
    },
  }, scope);
  assert.equal(multipleCtx.course_code, null);

  // Rejects basic_chat, missing release_id, mismatched release_id/major/F2 version
  assert.equal(buildTurnContextFromResponse({mode: 'basic_chat', reply: 'Hi', hus_answer: null}, scope), null);
  assert.equal(buildTurnContextFromResponse({
    mode: 'hus_rag',
    hus_answer: {status: 'answered', major: 'data_science', dataset: 'f2', citations: []},
  }, scope), null);
  assert.equal(buildTurnContextFromResponse({
    mode: 'hus_rag',
    hus_answer: {status: 'answered', major: 'mathematics', dataset: 'f2', release_id: 'rel-2026', citations: []},
  }, scope), null);
  assert.equal(buildTurnContextFromResponse({
    mode: 'hus_rag',
    hus_answer: {status: 'answered', major: 'data_science', dataset: 'f2', release_id: 'old-rel', citations: []},
  }, scope), null);
  assert.equal(buildTurnContextFromResponse({
    mode: 'hus_rag',
    hus_answer: {status: 'answered', major: 'data_science', version: 'QD9999-2020', dataset: 'f2', release_id: 'rel-2026', citations: []},
  }, scope), null);
});

test('buildRecentTurns caps to 2 chronological scoped turns, bounds lengths, ignores unscoped/trailing user, and strips citations', () => {
  const scope = {major: 'data_science', version: 'QD3569-2023', release_id: 'rel-2026'};
  const ctx = (dataset, course_code, evidence_ids = []) => ({
    major: 'data_science',
    version: 'QD3569-2023',
    release_id: 'rel-2026',
    dataset,
    course_code,
    evidence_ids,
  });
  const longQ = 'Q'.repeat(599) + '📚' + 'Q'.repeat(150);
  const longR = 'R'.repeat(1500);
  const convo = [
    // Old unscoped message -> ignored
    {role: 'user', text: 'Câu hỏi cũ'},
    {role: 'assistant', text: 'Trả lời cũ không có context'},
    // Different release -> ignored
    {role: 'user', text: 'Release cũ'},
    {role: 'assistant', text: 'Trả lời release cũ', context: {...ctx('f2', 'MAT1001'), release_id: 'rel-old'}},
    // Valid turn 1 (will be dropped once 3 valid turns exist)
    {role: 'user', text: 'Turn 1'},
    {role: 'assistant', text: 'Reply 1', context: ctx('f2', 'MAT1001')},
    // Valid turn 2
    {role: 'user', text: longQ},
    {role: 'assistant', text: longR + '\n\nNguồn [1]: PDF', citations: [{citation_id: '1', quote: 'raw quote', open_url: '/hus/sources/' + sha}],
      context: ctx('f3', 'MAT3507', ['f3:ds:MAT3507:content'])},
    // Valid turn 3
    {role: 'user', text: 'Còn nghề nghiệp?'},
    {role: 'assistant', text: 'Nghề nghiệp ngành KHDL.', context: ctx('f1', null, ['f1:ds:careers'])},
    // Incomplete trailing user message -> must not be echoed
    {role: 'user', text: 'Câu hỏi đang gửi'},
  ];

  const turns = buildRecentTurns(convo, scope);
  assert.equal(turns.length, 2);
  assert.equal(Array.from(turns[0].question).length, 600);
  assert.equal(turns[0].question.endsWith('📚'), true);
  assert.equal(turns[0].reply.length, 1200);
  assert.deepEqual(turns[0].context, ctx('f3', 'MAT3507', ['f3:ds:MAT3507:content']));
  assert.equal(turns[1].question, 'Còn nghề nghiệp?');
  assert.equal(turns[1].reply, 'Nghề nghiệp ngành KHDL.');
  assert.deepEqual(Object.keys(turns[0]).sort(), ['context', 'question', 'reply']);
  assert.equal(JSON.stringify(turns).includes('raw quote'), false);
  assert.equal(JSON.stringify(turns).includes('Câu hỏi đang gửi'), false);
});

test('buildChatPayload attaches recent_turns only for grounded_rag with provider and preserves legacy/course_context behavior', () => {
  const selected = {id: 'data_science', version: 'QD3569-2023'};
  const convo = [
    {role: 'user', text: 'MAT3507 có mấy tín chỉ?'},
    {role: 'assistant', text: 'MAT3507 có 4 tín chỉ.', context: {
      major: 'data_science',
      version: 'QD3569-2023',
      release_id: 'rel-2026',
      dataset: 'f2',
      course_code: 'MAT3507',
      evidence_ids: [],
    }},
  ];

  // grounded_rag + provider available -> attaches both course_context and recent_turns
  const grounded = buildChatPayload({
    question: 'môn đó có tiên quyết không?',
    selected,
    config: {answer_policy: 'grounded_rag', llm_rewrite_available: true, release_id: 'rel-2026'},
    conversation: convo,
    lastResolvedCourseCode: 'MAT3507',
  });
  assert.equal(grounded.recent_turns.length, 1);
  assert.deepEqual(grounded.course_context, {major: 'data_science', version: 'QD3569-2023', course_code: 'MAT3507'});

  // grounded_rag + empty convo -> omits recent_turns
  const groundedEmpty = buildChatPayload({
    question: 'MAT3507 có mấy tín chỉ?',
    selected,
    config: {answer_policy: 'grounded_rag', llm_rewrite_available: true, release_id: 'rel-2026'},
    conversation: [],
    lastResolvedCourseCode: null,
  });
  assert.equal('recent_turns' in groundedEmpty, false);

  // grounded_rag + provider unavailable -> omits recent_turns, preserves course_context
  const noProvider = buildChatPayload({
    question: 'môn đó có tiên quyết không?',
    selected,
    config: {answer_policy: 'grounded_rag', llm_rewrite_available: false, release_id: 'rel-2026'},
    conversation: convo,
    lastResolvedCourseCode: 'MAT3507',
  });
  assert.equal('recent_turns' in noProvider, false);
  assert.deepEqual(noProvider.course_context, {major: 'data_science', version: 'QD3569-2023', course_code: 'MAT3507'});

  // legacy policy + provider available -> omits recent_turns, uses legacy course_code
  const legacy = buildChatPayload({
    question: 'môn đó có tiên quyết không?',
    selected,
    config: {answer_policy: 'legacy', llm_rewrite_available: true, release_id: 'rel-2026'},
    conversation: convo,
    lastResolvedCourseCode: 'MAT3507',
  });
  assert.equal('recent_turns' in legacy, false);
  assert.equal(legacy.course_code, 'MAT3507');
});

test('normalizeStoredMessage preserves absent context for legacy/user messages and normalizes assistant context', () => {
  const legacyAssistant = normalizeStoredMessage({role: 'assistant', text: 'Old reply', citations: []});
  assert.equal('context' in legacyAssistant, false);

  const userWithContext = normalizeStoredMessage({
    role: 'user',
    text: 'Hi',
    context: {major: 'data_science', version: 'QD3569-2023', release_id: 'rel-2026', dataset: 'f2', course_code: 'MAT3507'},
  });
  assert.equal('context' in userWithContext, false);

  const scopedAssistant = normalizeStoredMessage({
    role: 'assistant',
    text: 'MAT3507 có 4 tín chỉ.',
    context: {
      major: 'data_science',
      version: 'QD3569-2023',
      release_id: 'rel-2026',
      dataset: 'f2',
      course_code: 'mat3507',
      evidence_ids: ['f3:ds:MAT3507', 'f3_1', 'f3:ds:MAT3507'],
      extra_field: 'dropped',
    },
  });
  assert.deepEqual(scopedAssistant.context, {
    major: 'data_science',
    version: 'QD3569-2023',
    release_id: 'rel-2026',
    dataset: 'f2',
    course_code: 'MAT3507',
    evidence_ids: ['f3:ds:MAT3507'],
  });
  assert.equal(normalizeTurnContext({major: 'invalid', version: 'v1', release_id: 'r1'}), null);
});

test('hus-lookup pre-warms /hus/config once on workspace:portal-data and deduplicates later tab activation', async () => {
  const source = fs.readFileSync(path.join(__dirname, '../../app/static/hus-lookup.js'), 'utf8');
  const listeners = new Map();
  const fetchCalls = [];
  const tabLookup = {
    classList: {contains: () => false},
    addEventListener() {},
  };
  const tabBtn = {
    listeners: [],
    addEventListener(type, fn) {
      if (type === 'click') this.listeners.push(fn);
    },
  };
  const lookupMajor = {
    value: '',
    disabled: false,
    replaceChildren() {},
    appendChild() {},
    addEventListener() {},
  };
  const sandbox = {
    document: {
      readyState: 'complete',
      getElementById(id) {
        if (id === 'tab-lookup') return tabLookup;
        if (id === 'tab-btn-lookup') return tabBtn;
        if (id === 'lookup-major') return lookupMajor;
        return null;
      },
      addEventListener(type, fn) {
        if (!listeners.has(type)) listeners.set(type, []);
        listeners.get(type).push(fn);
      },
      createElement() {
        return {appendChild() {}, setAttribute() {}};
      },
    },
    window: {
      location: {origin, hash: ''},
      addEventListener() {},
    },
    location: {origin, hash: ''},
    localStorage: {getItem: () => null, setItem() {}},
    sessionStorage: {getItem: () => null, setItem() {}, removeItem() {}},
    matchMedia: () => ({matches: false}),
    setTimeout,
    clearTimeout,
    URL,
    fetch(url, opts) {
      fetchCalls.push({url, opts});
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({
          majors: [
            {id: 'mathematics', label: 'Toán học', version: 'QD3565-2023'},
            {id: 'mathematics_informatics', label: 'Toán tin', version: 'QD3567-2023'},
            {id: 'computer_science', label: 'Khoa học máy tính và thông tin', version: 'QD3568-2023'},
            {id: 'data_science', label: 'Khoa học dữ liệu', version: 'QD3569-2023'},
          ],
        }),
      });
    },
  };

  vm.runInNewContext(source, sandbox);
  assert.equal(fetchCalls.length, 0);

  for (const fn of listeners.get('workspace:portal-data') || []) {
    fn({detail: {profile: {program: 'Khoa học dữ liệu'}}});
  }
  assert.equal(fetchCalls.length, 1);
  assert.equal(fetchCalls[0].url, '/hus/config');

  // Subsequent navigate / click while initializing or after initialized must not re-fetch /hus/config
  for (const fn of listeners.get('workspace:navigate') || []) {
    fn({detail: 'tab-lookup'});
  }
  for (const fn of tabBtn.listeners) {
    fn();
  }
  await new Promise(resolve => setImmediate(resolve));
  for (const fn of listeners.get('workspace:portal-data') || []) {
    fn({detail: {profile: {program: 'Khoa học dữ liệu'}}});
  }
  assert.equal(fetchCalls.filter(c => c.url === '/hus/config').length, 1);
});

test('hus-lookup renderSafeMarkdown keeps single ordered list with nested child bullets (tight and loose)', () => {
  const makeContainer = () => ({
    children: [],
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  });

  const tightText = [
    '1. Lập trình hướng đối tượng (MAT1202): Giới thiệu OOP',
    '- Khái niệm thành phần: Lớp, đối tượng, kế thừa',
    '2. Kiến trúc máy tính (MAT3500): Tổ chức phần cứng',
    '- Khái niệm thành phần: CPU, bộ nhớ, tập lệnh',
    '3. Hệ điều hành (MAT3501): Quản lý tài nguyên',
    '- Khái niệm thành phần: Tiến trình, luồng, lập lịch',
    '4. Cơ sở dữ liệu (MAT3507): Mô hình quan hệ',
    '- Khái niệm thành phần: SQL, chuẩn hóa, giao tác',
    '5. Cấu trúc dữ liệu và thuật toán (MAT3514): Phân tích thuật toán',
    '- Khái niệm thành phần: Cây, đồ thị, sắp xếp',
  ].join('\n');

  const looseText = [
    '1. Lập trình hướng đối tượng (MAT1202): Giới thiệu OOP',
    '',
    '- Khái niệm thành phần: Lớp, đối tượng, kế thừa',
    '',
    '2. Kiến trúc máy tính (MAT3500): Tổ chức phần cứng',
    '',
    '- Khái niệm thành phần: CPU, bộ nhớ, tập lệnh',
    '',
    '3. Hệ điều hành (MAT3501): Quản lý tài nguyên',
    '',
    '- Khái niệm thành phần: Tiến trình, luồng, lập lịch',
    '',
    '4. Cơ sở dữ liệu (MAT3507): Mô hình quan hệ',
    '',
    '- Khái niệm thành phần: SQL, chuẩn hóa, giao tác',
    '',
    '5. Cấu trúc dữ liệu và thuật toán (MAT3514): Phân tích thuật toán',
    '',
    '- Khái niệm thành phần: Cây, đồ thị, sắp xếp',
  ].join('\n');

  for (const sample of [tightText, looseText]) {
    const container = makeContainer();
    renderLookupMarkdown(sample, container);
    assert.equal(container.children.length, 1);
    const ol = container.children[0];
    assert.equal(ol.tagName, 'OL');
    assert.equal(ol.className, 'rag-ordered-list');
    assert.equal(ol.children.length, 5);
    for (const li of ol.children) {
      assert.equal(li.tagName, 'LI');
      assert.equal(li.children.length, 1);
      const nestedUl = li.children[0];
      assert.equal(nestedUl.tagName, 'UL');
      assert.equal(nestedUl.className, 'rag-content-list rag-nested-list');
      assert.equal(nestedUl.children.length, 1);
      assert.equal(nestedUl.children[0].tagName, 'LI');
      assert.match(nestedUl.children[0].innerHTML, /^Khái niệm thành phần:/);
    }
  }
});

test('hus-lookup renderSafeMarkdown normalizes relative indent for nested sub-bullets under ordered items', () => {
  const container = {
    children: [],
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  };
  renderLookupMarkdown([
    '1. Môn A',
    '  - Khái niệm',
    '    - Chi tiết sâu',
    '2. Môn B',
  ].join('\n'), container);

  assert.equal(container.children.length, 1);
  const ol = container.children[0];
  assert.equal(ol.tagName, 'OL');
  assert.equal(ol.children.length, 2);
  const nestedUl = ol.children[0].children[0];
  assert.equal(nestedUl.tagName, 'UL');
  assert.equal(nestedUl.className, 'rag-content-list rag-nested-list');
  assert.equal(nestedUl.children.length, 2);
  assert.equal(nestedUl.children[0].className, '');
  assert.equal(nestedUl.children[0].innerHTML, 'Khái niệm');
  assert.equal(nestedUl.children[1].className, 'rag-list-indent-1');
  assert.equal(nestedUl.children[1].innerHTML, 'Chi tiết sâu');
});

test('hus-lookup renderSafeMarkdown keeps loose ordered list continuous across blank lines', () => {
  const container = {
    children: [],
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  };
  renderLookupMarkdown('1. A\n\n2. B\n\n3. C', container);

  assert.equal(container.children.length, 1);
  const ol = container.children[0];
  assert.equal(ol.tagName, 'OL');
  assert.equal(ol.children.length, 3);
  assert.equal(ol.children[0].innerHTML, 'A');
  assert.equal(ol.children[1].innerHTML, 'B');
  assert.equal(ol.children[2].innerHTML, 'C');
});

test('hus-lookup renderSafeMarkdown renders standalone top-level ul after blank-line separated ol', () => {
  const container = {
    children: [],
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  };
  renderLookupMarkdown([
    '1. Bước 1',
    '2. Bước 2',
    '',
    '- Ghi chú độc lập A',
    '- Ghi chú độc lập B',
  ].join('\n'), container);

  assert.equal(container.children.length, 2);
  assert.equal(container.children[0].tagName, 'OL');
  assert.equal(container.children[0].children.length, 2);
  assert.equal(container.children[1].tagName, 'UL');
  assert.equal(container.children[1].className, 'rag-content-list');
  assert.equal(container.children[1].children.length, 2);
  assert.equal(container.children[1].children[0].innerHTML, 'Ghi chú độc lập A');
  assert.equal(container.children[1].children[1].innerHTML, 'Ghi chú độc lập B');
});

test('hus-lookup renderSafeMarkdown preserves start attribute when ordered list resumes after paragraph', () => {
  const container = {
    children: [],
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  };
  renderLookupMarkdown([
    '1. A',
    '2. B',
    '',
    'Đoạn xen giữa.',
    '',
    '3. C',
    '4. D',
  ].join('\n'), container);

  assert.equal(container.children.length, 3);
  assert.equal(container.children[0].tagName, 'OL');
  assert.equal(container.children[0].getAttribute('start'), null);
  assert.equal(container.children[1].tagName, 'P');
  assert.equal(container.children[2].tagName, 'OL');
  assert.equal(container.children[2].getAttribute('start'), '3');
  assert.equal(container.children[2].children.length, 2);
});

test('hus-lookup renderSafeMarkdown escapes XSS inside nested bullets under ordered items', () => {
  const container = {
    children: [],
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  };
  renderLookupMarkdown([
    '1. <b>A</b>',
    '- <script>alert(1)</script>',
    '2. <img src=x onerror=alert(2)>',
  ].join('\n'), container);

  const serialize = (node) => [node.innerHTML || '', ...(node.children || []).map(serialize)].join('\n');
  const html = serialize(container);

  assert.doesNotMatch(html, /<(?:b|script|img)\b/i);
  assert.match(html, /&lt;b&gt;A&lt;\/b&gt;/);
  assert.match(html, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  assert.match(html, /&lt;img src=x onerror=alert\(2\)&gt;/);
});

test('confirmedCourse and citedCourseCode exclude prerequisite_reference citations while keeping multi-course null', () => {
  const prereqRefCitations = [
    {citation_id: '1', metadata: {course_code: 'MAT2503'}},
    {citation_id: '2', metadata: {course_code: 'MAT2502', citation_role: 'prerequisite_reference'}},
  ];
  assert.equal(citedCourseCode(prereqRefCitations), 'MAT2503');
  assert.equal(
    confirmedCourse({
      status: 'answered',
      dataset: 'f2',
      facts: {course_code: 'MAT2503'},
      citations: prereqRefCitations,
    }),
    'MAT2503'
  );

  // Genuine multi-course F2 via used_course_codes -> null
  assert.equal(
    confirmedCourse({
      status: 'answered',
      dataset: 'f2',
      facts: {course_code: 'MAT2503', used_course_codes: ['MAT2503', 'MAT2502']},
      citations: [{citation_id: '1', metadata: {course_code: 'MAT2503'}}],
    }),
    null
  );

  // Genuine multi-course F2 via two non-reference citations -> null
  const multiCitations = [
    {citation_id: '1', metadata: {course_code: 'MAT2503'}},
    {citation_id: '2', metadata: {course_code: 'MAT2502'}},
  ];
  assert.equal(citedCourseCode(multiCitations), null);
  assert.equal(
    confirmedCourse({
      status: 'answered',
      dataset: 'f2',
      facts: {course_code: 'MAT2503'},
      citations: multiCitations,
    }),
    null
  );
});
