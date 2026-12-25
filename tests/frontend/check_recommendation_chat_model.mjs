import assert from 'node:assert/strict';
import * as chat from '../../app/static/recommendation-chat-model.mjs';

const row = (code, extra = {}) => ({code, name: `Môn ${code}`, name_en: `Course ${code}`, credits: 3,
  counted_in_total: true, requirement_type: 'required', groups: [], reasons: [], ...extra});
const needs = (...clauses) => [{kind: 'missing_prerequisites', missing_prerequisites: clauses}];
const group = {id: 'g', name: 'Tự chọn về Khoa học máy tính', required_credits: 6, earned_credits: 0};
const elective = (code, extra = {}) => row(code, {requirement_type: 'elective', groups: [group], ...extra});
const board = {program_id: 'khdl', context_revision: 'r1', plan_basis: 'b', can_plan: true,
  progress: {total: {required_credits: 135, earned_credits: 60}},
  selections: {track_required: true, tracks: [{id: 't1', name: 'Định hướng 1'}, {id: 't2', name: 'Định hướng 2'}],
    paths: [{id: 'thesis', name: 'Khóa luận tốt nghiệp'}, {id: 'courses', name: 'Học phần thay thế', allowed_track_ids: ['t1']}]},
  courses: {completed: [row('DONE')],
    eligible: [row('A'), row('B'), row('FAIL', {is_retake: true}), elective('E1'), elective('E2'), elective('E3'), row('F')],
    blocked: [row('NEXT', {reasons: needs(['A', 'X'])}), row('TWO', {reasons: needs(['B'])}),
      row('OFF', {reasons: [{kind: 'track_mismatch'}]})]}};
const options = {
  topics: [{id: 'statistics', label_vi: 'Thống kê', label_en: 'Statistics', codes: ['A', 'E1']},
    {id: 'databases', label_vi: 'Cơ sở dữ liệu', label_en: 'Databases', codes: ['E2']},
    {id: 'general_education', label_vi: 'Đại cương', label_en: 'General', codes: ['A']},
    {id: 'foreign_language', label_vi: 'Ngoại ngữ', label_en: 'Language', codes: ['A']},
    {id: 'wide', label_vi: 'Rộng', label_en: 'Wide', codes: ['A', 'B', 'FAIL', 'E1', 'E2', 'E3']},
    {id: 'gone', label_vi: 'Không còn', label_en: 'Gone', codes: ['DONE', 'NEXT']}],
  orientations: [{id: 'practice', codes: ['E1']}, {id: 'research', codes: ['NEXT']}]};
const course = (code, extra = {}) => ({code, credits: 3, name: `Môn ${code}`, name_en: `Course ${code}`,
  requirement_type: ['E1', 'E2', 'E3'].includes(code) ? 'elective' : 'required', group_name: null,
  needs_in_progress: null, unlocks: null, is_retake: false, is_improvement: false, fits_direction: null, ...extra});
const base = {board, settings: {...chat.defaultSettings(), path: 'thesis', track: 't1'}, studying: [],
  list: [course('A'), course('E1')], own: [], options, lang: 'vi'};
const ctx = extra => ({...base, ...extra});
const settings = extra => ({...base.settings, ...extra});

/* Choices offered. */
assert.deepEqual(chat.nextTermCodes(board, []), ['A', 'B', 'FAIL', 'E1', 'E2', 'E3', 'F']);
assert.deepEqual(chat.nextTermCodes(board, ['A', 'B']), ['FAIL', 'E1', 'E2', 'E3', 'F', 'NEXT', 'TWO']);
assert.deepEqual(chat.nextTermCodes(null, []), []);
const expected = {topics: [{id: 'statistics', label: 'Thống kê'}, {id: 'databases', label: 'Cơ sở dữ liệu'}],
  orientations: [{id: 'practice', label: 'Thực hành'}]};
assert.deepEqual(chat.offered(base), expected);
assert.deepEqual(chat.offered({board, options, lang: 'vi'}), expected, 'no settings or list');
assert.deepEqual(chat.offered(ctx({lang: 'en'})).topics[0], {id: 'statistics', label: 'Statistics'});
assert.deepEqual(chat.offered(ctx({options: null})), {topics: [], orientations: []});
const many = {topics: Array.from({length: 9}, (_, i) => ({id: `t${i}`, label_vi: `T${i}`, codes: ['A']})), orientations: []};
assert.equal(chat.offered(ctx({options: many})).topics.length, 6);
assert.deepEqual(chat.questionOrder(base), ['studying', 'track', 'path', 'priority', 'credits', 'topics', 'orientation']);
assert.deepEqual(chat.questionOrder(ctx({options: null, settings: settings({light: true}),
  board: {...board, selections: {}}})), ['studying', 'priority']);
assert.deepEqual(chat.questionOrder(ctx({board: null, options: null})), ['priority', 'credits']);
for (const lang of ['vi', 'en']) {
  for (const kind of chat.KINDS) {
    const spec = chat.questionSpec(kind, ctx({lang}));
    assert.equal(spec.kind, kind);
    assert.ok(spec.title && spec.options.length, `${kind} ${lang}`);
    assert.doesNotMatch(spec.title, /!/);
  }
}
const study = chat.questionSpec('studying', base);
assert.deepEqual([study.title, study.multi, study.find, study.none],
  ['Kỳ này bạn đang học những môn nào?', 30, true, 'Tôi không học môn nào']);
assert.deepEqual(study.options[0], {id: 'A', label: 'Môn A', sub: 'A'});
assert.equal(chat.questionSpec('topics', base).multi, 2);
assert.deepEqual(chat.questionSpec('credits', base).options.map(o => o.id), ['14', '16', '18']);
const narrow = {...board, progress: {total: {required_credits: 75}}};
assert.deepEqual(chat.questionSpec('credits', ctx({board: narrow})).options.map(o => o.id), ['14', '16', '18']);
assert.equal(chat.questionSpec('nothing', base), null);

/* Answers. */
const apply = (from, kind, value, extra) => chat.applyAnswer(from, kind, value, ctx(extra));
const start = chat.defaultSettings();
const light = apply(start, 'priority', 'light');
assert.deepEqual([light.priority, light.light, light.credits, light.creditsTouched], ['balanced', true, 14, true]);
assert.equal(start.light, false, 'input untouched');
assert.deepEqual([apply(light, 'credits', 17).light, apply(light, 'credits', '18').light], [true, false]);
assert.deepEqual([apply(start, 'credits', 99).credits, apply(start, 'credits', 2).credits, apply(start, 'credits', 'x').credits], [30, 10, 16]);
assert.equal(apply(start, 'credits', 18, {board: narrow}).credits, 18, 'the usual frame is only a reminder');
const back = apply(light, 'priority', 'graduation');
assert.deepEqual([back.priority, back.light, back.credits, back.creditsTouched], ['graduation', false, 16, false]);
const direct = apply(light, 'priority', {topics: ['databases'], orientation: 'practice'});
assert.deepEqual([direct.priority, direct.light, direct.topics, direct.orientation], ['direction', false, ['databases'], 'practice']);
assert.deepEqual(apply(start, 'studying', ['A']), start);
assert.deepEqual(apply(start, 'topics', ['a', 'a', 'b', 'c']).topics, ['a', 'b']);
assert.equal(apply(start, 'orientation', 'nope').orientation, '');
assert.equal(apply(settings({path: 'courses'}), 'track', 't2').path, 'thesis');
assert.equal(apply(start, 'track', 't1', {gpa4: 2}).path, 'courses');
assert.equal(apply(start, 'track', 't1').path, '', 'two options and no GPA');
assert.deepEqual(apply(start, 'topics', undefined), start);
assert.equal(chat.answerLabel('studying', ['A', 'B'], base), 'Môn A, Môn B');
assert.equal(chat.answerLabel('studying', [], base), 'Không học môn nào');
assert.equal(chat.answerLabel('credits', '16', base), '16 tín chỉ');
assert.equal(chat.answerLabel('topics', ['statistics'], ctx({lang: 'en'})), 'Statistics');
assert.equal(chat.answerLabel('priority', 'light', base), 'Học nhẹ trong kỳ này');
assert.equal(chat.answerLabel('priority', {topics: ['databases'], orientation: ''}, base), 'Học sát hướng: cơ sở dữ liệu');
assert.equal(chat.answerLabel('track', 't2', base), 'Định hướng 2');
const rows = extra => chat.choiceRows(ctx(extra));
const byKind = extra => Object.fromEntries(rows(extra).map(item => [item.kind, item]));
const picked = byKind({settings: settings({priority: 'direction', topics: ['databases'], orientation: 'practice'}),
  answered: ['orientation', 'topics', 'credits', 'priority']});
assert.deepEqual(['priority', 'credits', 'topics', 'orientation'].map(kind => picked[kind].value),
  ['Học sát hướng mình thích', '16 tín chỉ', 'Cơ sở dữ liệu', 'Thực hành']);
assert.equal(picked.priority.short, 'Học sát hướng');
const lightRows = byKind({settings: {...base.settings, ...light, path: 'thesis', track: 't1'}, answered: ['priority']});
assert.deepEqual([lightRows.priority.value, lightRows.priority.short, lightRows.priority.chosen, lightRows.credits.value],
  ['Học nhẹ trong kỳ này', 'Học nhẹ', true, '14 tín chỉ']);

/* Requests. */
const extra = {removed: ['B'], cohort: '68', thesisMinGpa4: 2.7};
const plain = chat.listPayload(ctx({own: ['E1', 'NEXT', 'B']}), extra);
assert.deepEqual(plain.pinned_course_codes, ['E1', 'NEXT'], 'a course the student added ahead stays');
assert.deepEqual(plain.excluded_course_codes, ['B']);
assert.deepEqual(plain.form_input, {values: {workload: null, target_credits: 16, interest_topics: [], orientation: null},
  explicit_fields: []});
const chosen = chat.listPayload(ctx({studying: ['A'], lang: 'en',
  settings: {...light, topics: ['statistics'], orientation: 'practice'}}), extra);
assert.deepEqual(chosen.form_input.values, {workload: 'light', target_credits: 14, interest_topics: ['statistics'], orientation: 'practice'});
assert.deepEqual(chosen.form_input.explicit_fields, ['target_credits', 'interest_topics', 'orientation', 'workload']);
assert.deepEqual([chosen.max_credits, chosen.language, chosen.in_progress_course_codes], [14, 'en', ['A']]);
const low = chat.listPayload(ctx({settings: settings({credits: 1, creditsTouched: true})}), extra);
assert.deepEqual([low.max_credits, low.form_input.values.target_credits, low.wide_credit_range], [10, 10, true]);
const top = chat.listPayload(ctx({settings: settings({credits: 30})}), extra);
assert.deepEqual([top.max_credits, top.wide_credit_range], [30, true]);
assert.ok(top.limit >= 15, 'the number of courses does not stop a 30-credit list');
assert.deepEqual([chat.alternativesPayload(ctx({settings: settings({credits: 11})}), extra, {fill: 2}).max_credits,
  chat.alternativesPayload(base, extra, {fill: 2}).wide_credit_range], [11, true]);
for (const [chosenSettings, required, thesis] of [
  [{priority: 'graduation'}, true, 'keep_terms'], [{priority: 'balanced'}, false, 'add_term'],
  [{priority: 'direction'}, false, 'add_term'], [{light: true}, false, 'add_term']]) {
  const sent = chat.listPayload(ctx({settings: settings(chosenSettings)}), extra);
  assert.deepEqual([sent.required_first, sent.solo_thesis], [required, thesis], JSON.stringify(chosenSettings));
}
const swap = chat.alternativesPayload(ctx({own: ['A', 'E1']}), extra, {replace: 'E1'});
assert.deepEqual([swap.count, swap.replace_code, swap.course_codes, swap.pinned_course_codes], [3, 'E1', ['A', 'E1'], ['A']]);
const fill = chat.alternativesPayload(base, extra, {fill: 3});
assert.deepEqual([fill.count, fill.fill_credits], [3, 3]);

const result = {recommendations: [{code: 'A'}, {code: 'B'}, {code: 'NEXT'}, {code: 'E1', group_name: group.name}],
  warnings: ['Đang giả định hoàn thành X', 'Cảnh báo riêng'],
  prerequisite_alerts: [{severity: 'blocked', root_code: 'Z'}, {severity: 'info'}]};
const accepted = chat.acceptList(result, base, {removed: ['B']});
assert.deepEqual(accepted.list.map(c => c.code), ['A', 'E1']);
assert.deepEqual([accepted.warnings, accepted.alerts.length, accepted.empty], [['Cảnh báo riêng'], 1, []]);
assert.deepEqual(chat.acceptList(result, base, {studyingUsed: ['A']}).list.map(c => c.code), ['B', 'NEXT', 'E1']);
const nothing = chat.acceptList({recommendations: [], plan_explanation: {headline: 'h', bundle_rationale: 'Hết môn.'}}, base);
assert.deepEqual([nothing.list, nothing.empty], [[], ['Hết môn.']]);

/* Reasons. */
assert.equal(chat.whyLine(course('A'), ctx({options: null})), 'Bắt buộc, bạn chưa học');
assert.equal(chat.whyLine(course('E1'), base), 'Tự chọn, bù nhóm Khoa học máy tính còn thiếu 6 tín chỉ');
assert.equal(chat.whyLine(course('NEXT'), ctx({studying: ['A']})), 'Bắt buộc, bạn chưa học; thường học sau Môn A đang học');
const fitted = ctx({settings: settings({topics: ['statistics'], orientation: 'practice'})});
assert.equal(chat.whyLine(course('E1'), fitted),
  'Tự chọn, bù nhóm Khoa học máy tính còn thiếu 6 tín chỉ; đúng chủ đề thống kê; thiên về thực hành');
assert.equal(chat.whyLine(course('A', {fits_direction: true}), {...fitted, options: null}), 'Bắt buộc, bạn chưa học; hợp với lựa chọn của bạn');
assert.match(chat.whyLine(course('FAIL', {is_retake: true}), base), /trượt/);
assert.match(chat.whyLine(course('E1'), ctx({lang: 'en'})), /^Elective for .* 6 credits short$/);
const details = chat.whyDetails(course('A'), base);
assert.ok(details.includes('Bạn đã đủ điều kiện tiên quyết để đăng ký.'));
assert.ok(!details.includes('Phải qua môn này mới học được Môn NEXT.'), 'NEXT accepts X too');
assert.ok(details.includes('Là một trong các môn mở đường cho Môn NEXT.'));
assert.ok(chat.whyDetails(course('B'), base).includes('Môn TWO thường học sau môn này.'));
const strictTwo = {...board, courses: {...board.courses, blocked: board.courses.blocked.map(item =>
  item.code === 'TWO' ? {...item, strict_prerequisites: true} : item)}};
assert.ok(chat.whyDetails(course('B'), ctx({board: strictTwo})).includes('Phải qua môn này mới học được Môn TWO.'));
assert.deepEqual(chat.dropped(ctx({board: strictTwo}), course('B')).quiet, ['Có 1 môn khác cần môn này làm tiên quyết.']);
const taking = chat.whyDetails(course('E1'), ctx({studying: ['E2']}));
assert.ok(taking.some(line => line.includes('còn thiếu 3 tín chỉ')) && taking.some(line => line.includes('đã trừ 3 tín chỉ')));
assert.ok(!chat.whyDetails(course('NEXT'), ctx({studying: ['A']})).includes('Bạn đã đủ điều kiện tiên quyết để đăng ký.'));
const why = (code, extraCtx) => chat.notListedWhy(code, ctx(extraCtx));
assert.match(why('DONE'), /đã học/);
assert.match(why('A'), /đang có trong danh sách/);
assert.match(why('B', {studying: ['B']}), /đang học/);
assert.match(why('NEXT'), /^Môn NEXT thường học sau Môn A hoặc X, bạn chưa qua môn đó\..*không tự đề xuất.*vẫn thêm được/);
assert.match(why('ZZZ'), /không thấy ZZZ/);
assert.match(why('OFF'), /chưa đăng ký được/);
assert.match(why('E3', {list: [course('E1'), course('E2')]}), /đã đủ tín chỉ/);
assert.match(why('B'), /học được kỳ tới.*các môn khác được chọn trước/);
assert.match(why('B', {removed: ['B']}), /bạn đã bỏ môn này/);
assert.match(why('NEXT', {lang: 'en'}), /usually follows Course A or X.*you can add it/);
assert.match(chat.explainOne('A', base).text, /^Môn A: Bắt buộc/);
const unlisted = chat.explainOne('B', base);
assert.match(unlisted.text, /các môn khác được chọn trước/);
assert.ok(unlisted.items.length > 1);
const early = chat.explainOne('NEXT', base);
assert.equal(early.text, why('NEXT'));
assert.ok(!early.items.some(item => early.text.includes(item.text)), 'the prerequisite sentence is said once');
for (const code of ['ZZZ', 'DONE']) {
  assert.deepEqual(chat.explainOne(code, base), {who: 'bot', text: why(code)});
}

/* Replies, both languages. */
const reasonedKinds = ['first', 'recomputed', 'swapped', 'dropped', 'added'];
for (const lang of ['vi', 'en']) {
  const at = ctx({lang});
  const messages = [chat.firstMessage(at, {}), chat.firstMessage(ctx({lang, list: []}), {}),
    chat.recomputedMessage(at, {before: [course('B')], reason: ''}), chat.swapped(at, course('B'), course('A')),
    chat.dropped(at, course('B')), chat.added(at, course('E1')), chat.invitation(at, course('B'), 9), chat.kept(at, course('A'), true),
    chat.kept(at, course('A'), false), chat.undone(at, 'Đã bỏ Môn A'), chat.explainAll(at),
    chat.explainAll(ctx({lang, list: []})), chat.explainOne('A', at), chat.explainOne('NEXT', at), chat.resumed(at)];
  for (const message of messages) {
    assert.equal(message.who, 'bot');
    assert.ok((message.text || message.quiet?.length) && !('card' in message));
    assert.doesNotMatch(JSON.stringify(message), /!|undefined|NaN|\[object/);
  }
  for (const message of messages.filter(item => item.reply)) {
    assert.ok(reasonedKinds.includes(message.reply.facts.event) && message.text);
    assert.equal(message.reply.lead, '');
    assert.doesNotMatch(message.text, /\d+ (môn|tín chỉ|courses?|credits?)/, 'reasons only, no counts');
  }
  assert.deepEqual(messages.map(item => item.reply?.facts.event).filter(Boolean), reasonedKinds);
  assert.ok(chat.choiceRows(at).length);
  assert.ok(chat.dockSummary(at));
}
const first = chat.firstMessage(ctx({answered: []}), {});
assert.match(first.text, /môn bắt buộc bạn còn thiếu: Môn A\b/);
assert.deepEqual(first.reply.facts.courses.map(c => [c.code, c.kind]), [['A', 'required'], ['E1', 'elective']]);
assert.equal(chat.dockSummary(base), '2 môn · 6 tín chỉ');
assert.equal(first.quiet[0], 'Tổng là 6 tín chỉ, thấp hơn 10 so với mức mặc định 16, vì các môn còn chọn được cho kỳ tới không ghép được đúng 16.');
assert.equal(first.quiet.at(-1), 'Bạn chưa cho biết các môn đang học, nên danh sách có thể có môn trùng.');
assert.equal(byKind({answered: []}).path.value, 'Khóa luận tốt nghiệp');
const full = [course('A'), course('B'), course('E1'), course('E2'), course('F')];
const told = ctx({list: full, studying: ['X', 'Y'], answered: ['studying', 'priority', 'credits'],
  settings: settings({creditsTouched: true, priority: 'direction'})});
const answered = chat.firstMessage(told, {warnings: ['Cảnh báo riêng']});
assert.equal(answered.reply.facts.priority, 'direction');
assert.match(answered.text, /ưu tiên hướng mình thích/);
assert.equal(answered.reply.facts.courses.filter(c => c.kind === 'required').length, 3);
assert.deepEqual([chat.dockSummary(told), chat.answerLabel('credits', told.settings.credits, told)], ['5 môn · 15 tín chỉ', '16 tín chỉ']);
assert.deepEqual(answered.quiet, ['Tổng là 15 tín chỉ, thấp hơn 1 so với mức bạn chọn, vì các môn còn chọn được cho kỳ tới không ghép được đúng 16.',
  'Cảnh báo riêng']);
const toldRows = Object.fromEntries(chat.choiceRows(told).map(item => [item.kind, item]));
assert.deepEqual([toldRows.path.value, toldRows.studying.short], ['Khóa luận tốt nghiệp', 'đang học 2 môn']);
assert.doesNotMatch(chat.firstMessage(ctx({list: [course('E1')]}), {}).text, /bắt buộc/);
assert.ok(!('path' in byKind({settings: settings({track: 't2'})})), 'one path only');
assert.doesNotMatch(JSON.stringify(chat.firstMessage(ctx({answered: ['studying']}), {})), /chưa cho biết/);
const bare = ctx({board: null, settings: chat.defaultSettings(), answered: []});
assert.ok(!chat.choiceRows(bare).some(item => ['path', 'studying'].includes(item.kind)));
assert.doesNotMatch(JSON.stringify(chat.firstMessage(bare, {})), /chưa cho biết|Đang tính theo/);
assert.ok(chat.firstMessage(ctx({settings: settings({topics: ['databases']})}), {}).quiet
  .includes('Chưa có môn nào trong danh sách khớp với chủ đề hoặc kiểu học bạn chọn.'));
const none = chat.firstMessage(ctx({list: []}), {empty: ['Hết môn.']});
assert.deepEqual([none.text, none.quiet[0], 'reply' in none], ['Tôi chưa chọn được môn nào cho kỳ tới.', 'Hết môn.', false]);
const redo = chat.recomputedMessage(base, {before: [course('A'), course('B')], reason: 'Bảng điểm đã thay đổi.',
  warnings: ['Không giữ được FAIL vì trùng nhóm', 'Khác'], notKept: [course('FAIL')]});
assert.ok(redo.text.startsWith('Bảng điểm đã thay đổi.\n\n'));
assert.equal(redo.reply.lead, 'Bảng điểm đã thay đổi.');
assert.deepEqual([redo.reply.facts.added, redo.reply.facts.removed, redo.reply.facts.later], [['E1'], ['B'], ['B']]);
assert.match(redo.text, /thêm Môn E1, và không còn Môn B\./);
assert.match(redo.text, /Môn B là môn bắt buộc, nên bạn vẫn phải học ở một kỳ sau\./);
assert.deepEqual(redo.quiet.slice(0, 2), ['Không giữ được môn bạn chọn: Môn FAIL.', 'Không giữ được FAIL vì trùng nhóm']);
assert.equal(redo.quiet.filter(line => line.includes('trùng nhóm')).length, 1);
// Required courses that are studied now, electives and courses no longer on the board are not "later".
assert.deepEqual(chat.recomputedMessage(ctx({studying: ['B']}), {before: [course('A'), course('B'), course('E2'), course('GONE'), course('F')]})
  .reply.facts.later, ['F']);
const still = chat.recomputedMessage(base, {before: base.list, reason: 'Lý do.'});
assert.match(still.text, /^Lý do\.\n\n.*danh sách vẫn giữ nguyên/);
assert.ok(!('reply' in still), 'nothing moved');
assert.ok(!('reply' in chat.recomputedMessage(ctx({list: []}), {before: base.list})), 'nothing left');
for (const message of [redo, chat.swapped(base, course('B'), course('E1')), chat.dropped(base, course('B')),
  chat.added(base, course('E1')), chat.undone(base, 'Đã bỏ Môn B')]) assert.ok(!('line' in message), 'the controller owns the trace');
const gone = chat.dropped(base, course('B'));
assert.match(gone.text, /bỏ Môn B.*môn bắt buộc/s);
assert.deepEqual([gone.reply.facts.removed, gone.reply.facts.later, gone.reply.facts.courses.map(c => c.code)], [['B'], ['B'], ['A', 'E1']]);
assert.deepEqual(gone.quiet, ['Có 1 môn khác thường học sau môn này.']);
assert.deepEqual(chat.dropped(base, course('E2')).reply.facts.later, []);
const traded = chat.swapped(ctx({list: [course('A')]}), course('E1'), course('A'));
assert.match(traded.quiet.join(' '), /vẫn còn thiếu 6/);
assert.deepEqual([traded.reply.facts.added, traded.reply.facts.removed, traded.reply.facts.later], [['A'], ['E1'], []]);
assert.deepEqual(chat.swapped(base, 'B', 'E1').reply.facts.later, ['B']);
assert.deepEqual(chat.added(base, 'E1').reply.facts.added, ['E1']);
// What a taken course still depends on is in the facts and said in the reason.
const waits = chat.added(ctx({studying: ['A'], list: [course('NEXT')]}), course('NEXT'));
assert.deepEqual(waits.reply.facts.courses[0].needs, ['A']);
assert.match(waits.text, /Môn NEXT thường học sau Môn A, môn bạn đang học kỳ này/);
assert.doesNotMatch(waits.text, /cần qua|mới đăng ký/);
assert.equal(chat.undone(base, 'Đã bỏ Môn B').text, 'Đã hoàn tác. Danh sách trở lại 2 môn, 6 tín chỉ.');
assert.equal(chat.explainAll(base).items.length, 2);
assert.deepEqual(chat.resumed(base), {who: 'bot', resumed: true, local: true,
  quiet: ['Tiếp tục cuộc trò chuyện trước. Danh sách đang có 2 môn, 6 tín chỉ.']});

/* Live list. */
const card = chat.cardView(ctx({own: ['A'], studying: ['B'], list: [course('A'), course('TWO')]}), c => c.code === 'A' ? 'unavailable' : null);
assert.deepEqual([card.title, card.total, card.empty], ['Danh sách kỳ tới', '2 môn · 6 tín chỉ', '']);
assert.deepEqual([card.rows[0].meta, card.rows[0].kept, card.rows[1].kept], ['A · 3 tín chỉ', true, false]);
assert.match(card.rows[0].warn, /chưa lưu được/);
assert.equal(card.rows[1].warn, 'Thường học sau Môn B, môn bạn đang học.');
assert.equal(chat.cardView(ctx({list: [], lang: 'en'}), () => null).empty, 'The list is empty.');
assert.equal(chat.dockSummary(ctx({list: [course('A')], lang: 'en'})), '1 course · 3 credits');

/* Stored state. */
const through = state => JSON.parse(JSON.stringify(state));
assert.deepEqual(chat.readState(through(chat.packState(chat.freshState()))), chat.freshState());
const state = {...chat.freshState(), stage: 'chat', step: 'topics', answered: ['studying'], queue: ['orientation'],
  settings: settings({topics: ['statistics']}), draft: chat.defaultSettings(), studying: ['A'], list: base.list, own: ['A'],
  removed: ['B'], revision: 'r1', saved: {id: 's', version: 2, signature: 'sig'}, runtime: 'dropped',
  history: [{label: 'Đã bỏ', settings: base.settings, studying: [], list: base.list, own: [], removed: [], revision: 'r1'}],
  messages: [{...chat.firstMessage(base, {}), card: true}, {who: 'user', text: 'Đổi', edit: 'credits', q: 'Câu', extra: 1},
    {...chat.explainAll(base), card: true, resumed: true}, chat.resumed(base), {who: 'bot', text: 'tạm', local: true}]};
const packed = chat.packState(state);
assert.equal(packed.runtime, undefined);
const telling = chat.packState({...state, messages: [{...chat.firstMessage(base, {}), card: true, token: 7, writing: true}]});
assert.ok(!['token', 'writing', 'reply'].some(key => key in telling.messages[0]) && telling.messages[0].text);
assert.deepEqual(packed.messages.map(m => Boolean(m.card)), [false, false, true]);
assert.ok(!packed.messages.some(m => 'extra' in m || 'resumed' in m || 'local' in m));
assert.deepEqual(chat.readState(through(packed)), packed);
assert.deepEqual(chat.readState(JSON.stringify(packed)), packed);
assert.deepEqual(chat.packState(packed), packed);
const reordered = Object.fromEntries(Object.entries(through(packed)).reverse());
assert.deepEqual(chat.readState(reordered), packed);
assert.equal(chat.packState({...state, messages: []}).messages.filter(m => m.card).length, 1);
assert.equal(chat.packState({...state, stage: 'intro'}).messages.filter(m => m.card).length, 0);
assert.equal(chat.packState({...state, step: 'swap'}).step, '');

const broken = change => { const copy = through(packed); change(copy); return chat.readState(copy); };
for (const change of [s => { s.v = 2; }, s => { s.stage = 'x'; }, s => { s.extra = 1; }, s => { delete s.queue; },
  s => { s.step = 'swap'; }, s => { s.answered = ['x']; }, s => { s.settings.credits = 99; }, s => { s.settings.credits = '16'; },
  s => { s.settings.topics = ['a', 'b', 'c']; }, s => { s.settings.direction = ''; }, s => { s.draft = 5; },
  s => { s.studying = [1]; }, s => { s.studying = Array.from({length: 31}, (_, i) => `C${i}`); },
  s => { s.list = {}; }, s => { s.list[0].credits = 1.5; }, s => { s.list[0].code = 'x'.repeat(41); },
  s => { s.list.push(s.list[0]); }, s => { s.own = [null]; }, s => { s.revision = 7; }, s => { s.saved.version = 0; },
  s => { s.history = Array(11).fill(s.history[0]); }, s => { s.history = [null]; }, s => { s.messages[0].who = 'admin'; },
  s => { s.messages[0].card = true; }, s => { delete s.messages[2].card; }, s => { s.messages[0].text = 'x'.repeat(2001); },
  s => { s.messages[1].link = 'http://x'; }, s => { s.messages[1].q = '\u0000'; }, s => { s.messages = 'x'; },
  s => { s.messages[1].local = true; }]) {
  assert.equal(broken(change), null, String(change));
}
for (const raw of [null, undefined, 5, 'x', '{', [], {}, 'x'.repeat(500000)]) assert.equal(chat.readState(raw), null);

// The server measures the spaced text, as Python's json.dumps writes it.
const stored = value => {
  const write = item => Array.isArray(item) ? `[${item.map(write).join(', ')}]` : item && typeof item === 'object'
    ? `{${Object.entries(item).map(([key, inner]) => `${JSON.stringify(key)}: ${write(inner)}`).join(', ')}}` : JSON.stringify(item);
  return Buffer.byteLength(write(value));
};
const long = chat.packState({...state, messages: Array.from({length: 300}, (_, i) => ({who: 'bot', text: `tin ${i}`,
  ...(i === 0 ? {card: true} : {})}))});
assert.equal(long.messages.length, 200);
assert.deepEqual([long.messages[0].text, long.messages[0].card, long.messages.at(-1).text], ['tin 0', true, 'tin 299']);
assert.deepEqual(chat.readState(through(long)), long);
const huge = chat.packState({...state, history: Array(20).fill(state.history[0]),
  messages: Array.from({length: 300}, (_, i) => ({who: 'bot', text: 'ữ'.repeat(1999), ...(i === 5 ? {card: true} : {})}))});
assert.ok(stored(huge) < 120000, String(stored(huge)));
assert.equal(huge.messages.filter(m => m.card).length, 1);
assert.deepEqual(chat.readState(through(huge)), huge);
const refs = Array.from({length: 100}, (_, i) => ({code: `R${i}`, name: 'ữ'.repeat(300), name_en: null}));
const heavy = chat.packState({...state, list: Array.from({length: 40}, (_, i) => course(`L${i}`, {unlocks: refs}))});
assert.ok(stored(heavy) < 120000);
assert.deepEqual(chat.readState(through(heavy)), heavy);
const split = chat.packState({...state, messages: [{who: 'user', text: `${'a'.repeat(1999)}😀`, card: true}]});
assert.equal(split.messages[0].text, 'a'.repeat(1999));

// A typed wish counts when any course of next term matches it, offered as a button or not.
{
  const at = extra => ctx({options: {topics: [{id: 'rare', codes: ['B']}, {id: 'far', codes: ['ZZZ']}], orientations: [{id: 'theory', codes: ['B']}]}, ...extra});
  const wish = (value, extra) => chat.possibleWish(value, at(extra));
  assert.deepEqual(wish({topics: ['far', 'rare'], orientation: 'research'}), {topics: ['rare'], orientation: ''});
  assert.deepEqual(wish({topics: [], orientation: 'theory'}), {topics: [], orientation: 'theory'});
  assert.equal(wish({topics: ['far'], orientation: ''}), null);
  // Without the options nothing is known, so the wish is passed on instead of denied.
  assert.deepEqual(wish({topics: ['far']}, {options: null}), {topics: ['far'], orientation: ''});
}
/* Facts for the writer: codes, ids and closed words only. */
const secretGroup = {id: 'g9', name: 'Tự chọn về TENNHOM', name_en: 'Electives in GROUPNAME', required_credits: 6, earned_credits: 0};
const manyCodes = Array.from({length: 25}, (_, i) => `M${i}`);
const wideBoard = {...board, student: {name: 'Nguyễn Văn A', mssv: '21000000', gpa4: 3.21},
  courses: {completed: [], blocked: [],
    eligible: manyCodes.map(code => row(code, {requirement_type: 'elective', groups: [secretGroup]}))}};
const wide = ctx({board: wideBoard, list: manyCodes.map(code => course(code, {requirement_type: 'elective',
  needs_in_progress: manyCodes.map(c => ({code: c, name: 'TEN'})), unlocks: manyCodes.map(c => ({code: c, name: 'TEN'}))})),
  settings: settings({topics: ['statistics'], orientation: 'practice'}), answered: ['priority']});
const crowded = chat.recomputedMessage(wide, {before: manyCodes.map(code => course(`OLD${code}`))}).reply.facts;
assert.deepEqual([crowded.courses.length, crowded.added.length, crowded.removed.length], [20, 20, 20]);
assert.deepEqual([crowded.courses[0].needs.length, crowded.courses[0].opens.length, crowded.courses[0].group], [5, 5, 'g9']);
assert.equal(crowded.priority, 'balanced', 'answered, so it is told');
assert.equal(chat.firstMessage(base, {}).reply.facts.priority, '', 'a default is not told');
assert.equal(chat.firstMessage(ctx({settings: settings({light: true})}), {}).reply.facts.priority, 'light');
assert.deepEqual(Object.keys(crowded).sort(),
  ['added', 'courses', 'event', 'later', 'orientation', 'priority', 'removed', 'thesis', 'topics']);
assert.deepEqual(Object.keys(crowded.courses[0]).sort(), ['code', 'group', 'kind', 'needs', 'opens', 'orientation', 'topics']);
const allowed = new Set([...manyCodes, ...manyCodes.map(code => `OLD${code}`), 'g9', 'statistics', 'practice', 'balanced',
  'recomputed', 'elective', '']);
const onlyClosed = value => {
  if (typeof value === 'boolean') return;
  if (value && typeof value === 'object') return Object.values(value).forEach(onlyClosed);
  assert.ok(allowed.has(value), `fact ${JSON.stringify(value)}`);
};
onlyClosed(crowded);
assert.deepEqual(['retake', 'improvement', 'graduation', 'other'], chat.firstMessage(ctx({list: [course('A', {is_retake: true}),
  course('B', {is_improvement: true}), course('F', {requirement_type: 'graduation'}), course('E3', {requirement_type: ''})]}), {})
  .reply.facts.courses.map(c => c.kind));

/* Thesis. */
const thesisRow = row('KL', {name: 'Khóa luận tốt nghiệp', requirement_type: 'graduation'});
const thesisBoard = {...board, selections: {...board.selections,
  paths: [{id: 'thesis', name: 'Khóa luận', course_codes: ['KL']}, {id: 'courses', name: 'Thay thế', course_codes: ['A']}]},
  courses: {...board.courses, eligible: [...board.courses.eligible, thesisRow]}};
const kl = course('KL', {name: 'Khóa luận tốt nghiệp', requirement_type: 'graduation'});
const withThesis = extra => ctx({board: thesisBoard, ...extra});
const thesisOf = message => message.reply.facts.thesis;
assert.equal(thesisOf(chat.firstMessage(withThesis({list: [course('A'), kl]}), {})), 'now');
assert.equal(thesisOf(chat.firstMessage(withThesis(), {})), 'later');
assert.equal(thesisOf(chat.firstMessage(withThesis({studying: ['KL']}), {})), '', 'being studied');
assert.equal(thesisOf(chat.firstMessage(withThesis({settings: settings({path: 'courses'})}), {})), '', 'no thesis in this option');
assert.equal(thesisOf(chat.firstMessage(base, {})), '');
assert.equal(thesisOf(chat.added(withThesis({list: [course('A'), kl]}), kl)), 'now');
assert.equal(thesisOf(chat.dropped(withThesis(), kl)), 'later');
assert.equal(thesisOf(chat.added(withThesis({list: [course('A'), kl]}), course('A'))), '', 'the thesis did not move');
assert.equal(thesisOf(chat.recomputedMessage(withThesis(), {before: [course('A'), course('E1'), kl]})), 'later');

/* Invitation. */
const invite = chat.invitation(base, course('B'), 9);
assert.ok(!('reply' in invite) && invite.text.includes('Môn B (3 tín chỉ)') && invite.text.includes('9 tín chỉ'));
assert.match(invite.text, /bắt buộc.*mở đường cho Môn TWO/);
assert.match(chat.invitation(ctx({lang: 'en'}), course('B'), 9).text, /Course B \(3 credits\).*9 credits.*Course TWO/);
assert.match(chat.invitation(ctx({settings: settings({priority: 'graduation'})}), course('F'), 9).text, /học sớm/);
assert.match(chat.invitation(ctx({settings: settings({topics: ['statistics']})}), course('A', {unlocks: []}), 9).text, /mảng thống kê/);

/* Why the list was worked out again. */
const reasonFor = (now, was, studyingChanged = false, lang = 'vi') =>
  chat.changeReason(ctx({lang, settings: settings(now)}), settings(was), studyingChanged);
for (const lang of ['vi', 'en']) {
  const cases = [
    [{light: true, credits: 14}, {}, false, /nhẹ nhàng/, /lighter term/],
    [{path: 'courses', priority: 'graduation'}, {}, false, /hướng ra trường/, /how you will graduate/],
    [{track: 't2'}, {}, false, /hướng ra trường/, /how you will graduate/],
    [{priority: 'graduation', credits: 18}, {}, false, /ra trường đúng hạn/, /graduate on time/],
    [{priority: 'direction'}, {}, false, /hướng mình thích/, /your own direction/],
    [{}, {priority: 'graduation'}, false, /cân nhắc đều/, /everything evenly/],
    [{}, {light: true}, false, /cân nhắc đều/, /everything evenly/],
    [{credits: 14, topics: ['statistics']}, {}, false, /ít tín chỉ hơn/, /fewer credits/],
    [{credits: 18}, {}, false, /nhiều hơn/, /more credits/],
    [{topics: ['statistics']}, {}, true, /sở thích/, /interests/],
    [{orientation: 'practice'}, {}, false, /sở thích/, /interests/],
    [{}, {}, true, /đang học thay đổi/, /are taking changed/],
  ];
  for (const [now, was, studyingChanged, vi, en] of cases) {
    assert.match(reasonFor(now, was, studyingChanged, lang), lang === 'vi' ? vi : en, JSON.stringify([now, was]));
  }
  assert.equal(reasonFor({}, {}, false, lang), '');
}

/* The credits slider. */
const slider = chat.questionSpec('credits', base).slider;
assert.deepEqual([slider.min, slider.max, slider.marks, slider.unit], [10, 30, [10, 15, 20, 25, 30], 'tín chỉ']);
assert.deepEqual(Object.keys(slider.hints).map(Number), Array.from({length: 21}, (_, i) => 10 + i));
assert.equal(slider.hints[25], 'Cần khoảng 3 kỳ để đủ tín chỉ');
assert.equal(chat.questionSpec('credits', ctx({lang: 'en'})).slider.unit, 'credits');
assert.ok(!('slider' in chat.questionSpec('priority', base)));

/* Leading answers of chats stored by the previous version. */
const pair = [{who: 'bot', q: 'Câu'}, {who: 'user', text: 'Đáp'}];
const listed = {who: 'bot', card: true, text: 'Danh sách'};
assert.equal(chat.leadingAnswers([...pair, ...pair, listed, ...pair]), 4);
assert.equal(chat.leadingAnswers([listed, ...pair]), 0, 'only leading pairs');
assert.equal(chat.leadingAnswers([...pair, {who: 'bot', q: 'Câu', text: 'Nói thêm'}, pair[1], listed]), 2);
assert.equal(chat.leadingAnswers([...pair, pair[0], listed]), 2, 'a question without an answer stays');
assert.equal(chat.leadingAnswers([]), 0);
assert.equal(chat.leadingAnswers([listed]), 0, 'new chat');
const capped = [...pair, listed, ...Array.from({length: 197}, () => ({who: 'user', text: 'x'}))];
assert.deepEqual([capped.length, chat.leadingAnswers(capped), chat.leadingAnswers(capped.slice(0, 199))], [200, 0, 2]);

/* The "Bạn đã chọn" block. */
const named = {...board, selections: {track_required: true,
  tracks: [{id: 't1', name: 'Định hướng 1', name_en: 'Track 1'}, {id: 't2', name: 'Định hướng 2'}],
  paths: [{id: 'thesis', name: 'Khóa luận tốt nghiệp', name_en: 'Graduation thesis'},
    {id: 'courses', name: 'Học phần thay thế', allowed_track_ids: ['t1']}]}};
const view = extra => chat.choiceRows(ctx({board: named, ...extra}))
  .map(item => [item.kind, item.chosen, item.value, item.short]);
const untouched = {settings: chat.defaultSettings(), answered: []};
assert.deepEqual(view(untouched), [['studying', false, '', 'không học môn nào'], ['track', false, '', ''], ['path', false, '', ''],
  ['priority', false, 'Cân bằng các yếu tố', 'Cân bằng'], ['credits', false, '16 tín chỉ', ''],
  ['topics', false, '', ''], ['orientation', false, '', '']]);
assert.deepEqual(view({...untouched, lang: 'en'}), [['studying', false, '', 'not taking any course'], ['track', false, '', ''], ['path', false, '', ''],
  ['priority', false, 'Balance everything', 'Balanced'], ['credits', false, '16 credits', ''],
  ['topics', false, '', ''], ['orientation', false, '', '']]);
const everything = {answered: [...chat.KINDS], studying: ['A'], settings: settings({priority: 'graduation', credits: 18,
  creditsTouched: true, topics: ['statistics'], orientation: 'practice'})};
assert.deepEqual(view(everything), [['studying', true, 'Môn A', 'đang học 1 môn'], ['track', true, 'Định hướng 1', ''],
  ['path', true, 'Khóa luận tốt nghiệp', ''], ['priority', true, 'Ra trường đúng hạn hoặc sớm hơn', 'Ra trường đúng hạn'],
  ['credits', true, '18 tín chỉ', ''], ['topics', true, 'Thống kê', ''], ['orientation', true, 'Thực hành', '']]);
assert.deepEqual(view({...everything, lang: 'en'}), [['studying', true, 'Course A', 'taking 1 course'], ['track', true, 'Track 1', ''],
  ['path', true, 'Graduation thesis', ''], ['priority', true, 'Graduate on time or sooner', 'Graduate on time'],
  ['credits', true, '18 credits', ''], ['topics', true, 'Statistics', ''], ['orientation', true, 'Practice', '']]);
assert.ok(chat.choiceRows(ctx(everything)).every(item => item.label));
assert.deepEqual(byKind({answered: ['studying', 'topics']}).studying.value, 'Không học môn nào');
assert.deepEqual([byKind({answered: ['topics']}).topics.chosen, byKind({answered: ['topics']}).topics.value], [false, '']);
for (const lang of ['vi', 'en']) {
  const lightTerm = view({lang, answered: ['priority'], settings: {...chat.defaultSettings(), light: true, credits: 14, creditsTouched: true}});
  assert.ok(lightTerm.some(item => item[0] === 'credits' && item.join(' ').includes('14')), 'a light term shows the number it uses');
  assert.deepEqual(lightTerm.find(item => item[0] === 'priority').slice(1),
    lang === 'vi' ? [true, 'Học nhẹ trong kỳ này', 'Học nhẹ'] : [true, 'A light term', 'A light term']);
  // A programme without tracks, and one with a single graduation option.
  const plainBoard = {...named, selections: {paths: named.selections.paths.slice(0, 1)}};
  const single = chat.choiceRows(ctx({board: plainBoard, lang})).map(item => item.kind);
  assert.ok(!single.includes('track') && !single.includes('path'), lang);
}

/* English names of groups, tracks and graduation options. */
assert.deepEqual(chat.questionSpec('track', ctx({board: named, lang: 'en'})).options.map(o => o.label), ['Track 1', 'Định hướng 2']);
assert.deepEqual(chat.questionSpec('path', ctx({board: named, lang: 'en'})).options.map(o => o.label), ['Graduation thesis', 'Học phần thay thế']);
assert.equal(chat.questionSpec('path', ctx({board: named})).options[0].label, 'Khóa luận tốt nghiệp');
assert.equal(chat.answerLabel('track', 't1', ctx({board: named, lang: 'en'})), 'Track 1');
const englishGroup = {...group, name_en: 'Electives in Computer Science'};
const englishBoard = {...board, courses: {...board.courses, eligible: [elective('E1', {groups: [englishGroup]})]}};
assert.match(chat.whyLine(course('E1'), ctx({board: englishBoard, lang: 'en'})), /^Elective for Computer Science, /);
assert.ok(chat.whyDetails(course('E1'), ctx({board: englishBoard, lang: 'en'})).some(line => line.includes('“Electives in Computer Science”')));
assert.match(chat.firstMessage(ctx({board: englishBoard, lang: 'en', list: [course('E1')]}), {}).text, /Computer Science group/);

/* Studying ahead: only an internship insists on its prerequisites. MAT1207 and MAT3374 in the same term. */
{
  const named = (code, name, extraRow = {}) => row(code, {name, name_en: name, ...extraRow});
  const pairBoard = {...board, selections: {}, courses: {completed: [], eligible: [named('MAT3507', 'Cơ sở dữ liệu')],
    blocked: [named('MAT3374', 'Thực tập phát triển phần mềm', {strict_prerequisites: true, reasons: needs(['MAT3507'])}),
      named('MAT1207', 'Công nghệ phần mềm', {reasons: needs(['MAT3374'])})]}};
  const at = extraCtx => ({...base, board: pairBoard, options: null, list: [], settings: chat.defaultSettings(), ...extraCtx});
  const spec = chat.questionSpec('studying', at());
  assert.deepEqual(spec.options.map(option => [option.id, option.sub]), [['MAT3507', 'MAT3507'],
    ['MAT3374', 'MAT3374 · cần qua Cơ sở dữ liệu trước'],
    ['MAT1207', 'MAT1207 · thường học sau Thực tập phát triển phần mềm']]);
  assert.equal(chat.questionSpec('studying', at({lang: 'en'})).options[2].sub,
    'MAT1207 · usually follows Thực tập phát triển phần mềm');
  const note = 'Công nghệ phần mềm thường học sau Thực tập phát triển phần mềm, bạn chưa qua môn đó.';
  assert.equal(chat.aheadNote(at(), 'MAT1207'), note);
  assert.equal(chat.aheadNote(at({studying: ['MAT3374']}), 'MAT1207'), '', 'studied now');
  assert.equal(chat.aheadNote(at(), 'MAT3507'), '');
  assert.equal(chat.cardView(at({list: [course('MAT1207')]}), () => null).rows[0].warn, note);
  assert.deepEqual(chat.nextTermCodes(pairBoard, []), ['MAT3507'], 'the system proposes nothing out of order');

  // The internship keeps the firm wording, and names what is missing.
  assert.match(chat.notListedWhy('MAT3374', at()), /là môn thực tập nên bạn cần qua Cơ sở dữ liệu trước/);
  assert.match(chat.notListedWhy('MAT3374', at({lang: 'en'})), /internship, so you need a pass in Cơ sở dữ liệu first/);
  const taking = at({studying: ['MAT3507'], list: [course('MAT3374')]});
  assert.equal(chat.aheadNote(taking, 'MAT3374'), '');
  assert.match(chat.whyLine(course('MAT3374'), taking), /cần qua Cơ sở dữ liệu đang học/);
  assert.match(chat.cardView(taking, () => null).rows[0].warn, /nếu trượt thì chưa đăng ký được/);
  assert.match(chat.added(taking, 'MAT3374').text, /cần qua Cơ sở dữ liệu trong kỳ này thì mới đăng ký được/);
  const ordinary = at({studying: ['MAT3374'], list: [course('MAT1207')]});
  assert.doesNotMatch(JSON.stringify([chat.added(ordinary, 'MAT1207'), chat.whyDetails(course('MAT1207'), ordinary),
    chat.cardView(ordinary, () => null)]), /cần qua|mới đăng ký|chưa đăng ký được|cần học qua/);
}

/* Why the list is short: programme finished, nothing else open, courses that do not add up, thesis kept back. */
{
  const needsMore = 'Bạn cần thêm ít nhất 10 tín chỉ để đủ yêu cầu CTĐT; hệ thống đã điều chỉnh mục tiêu gợi ý sát mức này.';
  const neededEn = 'At least 10 more credits are needed to meet all requirements; the target recommendation credits have been adjusted to match.';
  const chosenTwentyFour = settings({credits: 24, creditsTouched: true});
  const nearly = {...board, progress: {total: {required_credits: 135, earned_credits: 129}},
    courses: {completed: [], blocked: [], eligible: [row('A'), elective('E1'), elective('E2'), elective('E3')]}};
  const done = ctx({board: nearly, settings: chosenTwentyFour});
  const finished = chat.firstMessage(done, {warnings: [needsMore, 'Cảnh báo riêng']});
  assert.equal(finished.quiet[0], 'Bạn chỉ còn 6 tín chỉ nữa là đủ chương trình, nên kỳ tới không cần học tới 24.');
  assert.ok(finished.quiet.includes('Cảnh báo riêng') && !finished.quiet.includes(needsMore));
  const finishedEn = chat.firstMessage({...done, lang: 'en'}, {warnings: [neededEn]});
  assert.match(finishedEn.quiet[0], /^You only need 6 credits more to complete the programme/);
  assert.ok(!finishedEn.quiet.includes(neededEn));
  // Credits filled by surplus electives do not finish a programme that still misses a required course.
  const missing = {...nearly, courses: {...nearly.courses, eligible: [...nearly.courses.eligible, row('F')]}};
  assert.doesNotMatch(chat.firstMessage({...done, board: missing}, {}).quiet[0], /đủ chương trình/);

  const only = {...board, courses: {completed: [], blocked: [], eligible: [row('A'), elective('E1')]}};
  assert.match(chat.firstMessage(ctx({board: only, settings: chosenTwentyFour}), {}).quiet[0],
    /không còn môn nào khác mở được cho bạn/);
  assert.match(chat.firstMessage(ctx({board: only, settings: chosenTwentyFour, lang: 'en'}), {}).quiet[0],
    /no other course open to you/);
  const uneven = chat.firstMessage(ctx({settings: chosenTwentyFour}), {warnings: [needsMore]});
  assert.match(uneven.quiet[0], /không ghép được đúng 24/);
  assert.ok(uneven.quiet.includes(needsMore), 'kept when the note does not give that reason');

  // An unchanged list does not repeat the credit sentences.
  const again = chat.recomputedMessage(done, {before: done.list, warnings: [needsMore, 'Cảnh báo riêng']});
  assert.deepEqual(again.quiet, ['Cảnh báo riêng']);
  assert.match(chat.recomputedMessage(done, {before: [course('A')]}).quiet[0], /đủ chương trình/);
}

/* The thesis takes the last term: 22 credits left are 15 of ordinary courses and the thesis of 7. */
{
  const kl7 = row('KL', {name: 'Khóa luận tốt nghiệp', requirement_type: 'graduation', credits: 7});
  const lastBoard = {...board, progress: {total: {required_credits: 135, earned_credits: 113}}, selections: {
    paths: [{id: 'thesis', name: 'Khóa luận', course_codes: ['KL']}]},
    courses: {completed: [], blocked: [], eligible: [...'ABCDF'].map(code => row(code)).concat(kl7)}};
  const five = [...'ABCDF'].map(code => course(code));
  const at = extraCtx => ctx({board: lastBoard, options: null, list: five, ...extraCtx});
  const sentence = 'Bạn còn 22 tín chỉ, trong đó khóa luận 7 để riêng kỳ cuối, nên kỳ tới chỉ xếp 15.';
  const hint = sentence.replace('15.', 'khoảng 15.');
  const hints = chat.questionSpec('credits', at()).slider.hints;
  assert.equal(hints[10], 'Cần khoảng 3 kỳ để đủ tín chỉ');
  assert.equal(hints[15], 'Cần khoảng 2 kỳ để đủ tín chỉ');
  assert.equal(hints[24], hint);
  assert.equal(hints[30], hint);
  assert.match(chat.questionSpec('credits', at({lang: 'en'})).slider.hints[30],
    /22 credits left, 7 of them the thesis kept for your last term, so next term holds about 15/);
  const warned = ['KL: Khóa luận nên học một mình hoặc cùng nhiều nhất một môn, nên để dành cho kỳ sau.',
    'Bạn cần thêm ít nhất 22 tín chỉ để đủ yêu cầu CTĐT; hệ thống đã điều chỉnh mục tiêu gợi ý sát mức này.'];
  const short = (list, asked) => `Phương án có ${list} tín chỉ, ít hơn mức ${asked}–${asked} tín chỉ bạn chọn. Lý do: `;
  const told = (credits, list = five) => chat.firstMessage(at({list, settings: settings({credits, creditsTouched: true})}),
    {warnings: [...warned, `${short(list.reduce((sum, item) => sum + item.credits, 0), credits)}khóa luận KL chưa được xếp trong kỳ này.`]}).quiet;
  for (const credits of [24, 30]) {
    const quiet = told(credits);
    assert.equal(quiet[0], sentence);
    assert.doesNotMatch(quiet.join(' '), /không ghép được|nên học một mình|cần thêm ít nhất|Phương án có/);
  }
  assert.doesNotMatch(told(15).join(' '), /tín chỉ, thấp hơn|khóa luận 7/);
  assert.match(told(10, five.slice(0, 3)).join(' '), /không ghép được đúng 10/);
  assert.doesNotMatch(told(10, five.slice(0, 3)).join(' '), /Phương án có/);
  // A reason of the student's own making is kept.
  const excluded = `${short(9, 10)}bạn đã loại D.`;
  assert.ok(chat.firstMessage(at({list: five.slice(0, 3), settings: settings({credits: 10, creditsTouched: true})}),
    {warnings: [excluded]}).quiet.includes(excluded));
}
console.log('recommendation chat model checks passed');

/* A typed number below the lowest target: nothing changes, the reply fits the list. */
{
  const list = credits => ctx({list: [course('A', {credits})]});
  for (const text of ['tối đa 8 tín chỉ', 'không quá 8 tín chỉ', 'Toi da 8 tin chi', 'nhiều nhất 8 tín chỉ',
    'tối đa 8', 'ko quá 8', 'khong vuot qua 8', 'no more than 8', 'not more than 8', 'at most 8', 'up to 8 credits']) {
    assert.equal(chat.belowMinimum(list(7), 8, text),
      'Danh sách đang 7 tín chỉ, không vượt mức 8 bạn đưa ra, nên tôi giữ nguyên.', text);
    assert.equal(chat.belowMinimum(list(16), 8, text),
      'Mức thấp nhất tôi chọn được cho một kỳ là 10 tín chỉ. Danh sách đang 16 tín chỉ. Bạn gõ “10 tín chỉ” để tôi xếp lại, hoặc bỏ bớt môn nhé.', text);
  }
  assert.equal(chat.belowMinimum(ctx({...list(7), lang: 'en'}), 8, 'max 8 credits'),
    'The list has 7 credits, within the limit of 8 you gave, so I left it as it is.');
  assert.match(chat.belowMinimum(ctx({...list(16), lang: 'en'}), 8, 'max 8 credits'), /lowest target.*10 credits.*16 credits.*Type “10 credits”.*remove a course/);
  assert.match(chat.belowMinimum(list(9), 8, 'tối đa 8'), /đang 9 tín chỉ\. Muốn ít hơn, bạn bỏ bớt một môn/);
  assert.equal(chat.belowMinimum(list(7), 8, '8 tín chỉ'),
    'Mức thấp nhất tôi chọn được cho một kỳ là 10 tín chỉ. Danh sách đang 7 tín chỉ, tôi giữ nguyên.');
  assert.match(chat.belowMinimum(list(16), 8, '8 tín chỉ'), /bỏ bớt môn/);
  assert.equal(chat.belowMinimum(list(7), 10, 'tối đa 10'), '');
  assert.equal(chat.belowMinimum(list(7), 31, 'tối đa 31'), '');
  assert.equal(chat.belowMinimum(ctx({list: []}), 8, 'tối đa 8'), '');
  assert.equal(chat.belowMinimum(ctx({board: null}), 8, 'tối đa 8'), '');
}

/* Why nothing can be added. */
{
  const thesisRow = row('KL', {name: 'Khóa luận tốt nghiệp', requirement_type: 'graduation', credits: 7});
  const make = ({eligible, blocked = [], earned, total = 129}) => ({can_plan: true,
    progress: {total: {earned_credits: earned, required_credits: total}, selected_graduation_path_id: 'p'},
    selections: {paths: [{id: 'p', course_codes: ['KL']}]}, courses: {completed: [], eligible, blocked}});
  const why = (board, extra = {}) => chat.noAddReason({board, settings: {...chat.defaultSettings(), path: 'p'},
    studying: [], list: [], removed: [], lang: 'vi', ...extra});
  const listed = (code, credits) => ({code, credits, name: `Môn ${code}`});

  // Only the thesis is left and it is already the list.
  const last = make({eligible: [thesisRow], earned: 122});
  assert.equal(why(last, {list: [listed('KL', 7)]}),
    'Bạn chỉ còn khóa luận, môn này đã có trong danh sách và chiếm riêng kỳ tới, nên không còn gì để thêm.');
  assert.match(why(last, {list: [listed('KL', 7)], lang: 'en'}), /^Only the thesis is left/);
  // The thesis waits for a term of its own: the list holds all the rest.
  const held = make({eligible: [...['A', 'B', 'C', 'D', 'E'].map(code => row(code)), thesisRow], earned: 107});
  const rest = ['A', 'B', 'C', 'D', 'E'].map(code => listed(code, 3));
  assert.match(why(held, {list: rest}), /chỉ còn khóa luận 7 tín chỉ, để riêng một kỳ cuối/);
  assert.match(why(held, {list: rest, lang: 'en'}), /only the thesis of 7 credits is left/);
  // Completed, being studied and listed cover everything.
  const covered = make({eligible: [row('A', {credits: 8}), row('B', {credits: 7}), row('C', {credits: 7}),
    elective('E1', {groups: [{...group, required_credits: 3}]})], earned: 104});
  const args = {studying: ['A', 'B', 'E1'], list: [listed('C', 7)]};
  assert.equal(why(covered, args),
    'Tính cả môn đã học, môn đang học và danh sách này, bạn đã đủ môn bắt buộc, nhóm tự chọn và tín chỉ, nên không cần thêm môn nào.');
  assert.match(why(covered, {...args, lang: 'en'}), /nothing to add/);
  // Credits still short with nothing to explain it, and a free course left over: not proven.
  assert.equal(why(make({eligible: [row('A')], earned: 100}), {list: [listed('A', 3)]}), '');
  // A course that could be added but was not offered: not proven.
  assert.equal(why(make({eligible: [row('A')], earned: 100})), '');
  // Prerequisites first: the internship insists, another course may be added by name.
  const internship = row('TT', {strict_prerequisites: true, reasons: needs(['X'])});
  assert.equal(why(make({eligible: [], blocked: [internship], earned: 126})),
    'Các môn bạn còn thiếu (Môn TT) cần học môn tiên quyết trước, nên tôi chưa thêm được.');
  assert.match(why(make({eligible: [], blocked: [row('N', {reasons: needs(['X'])})], earned: 126})),
    /tiên quyết trước.*gõ “thêm” cùng tên môn/);
  assert.match(why(make({eligible: [], blocked: [row('Z', {reasons: [{kind: 'not_offered'}]})], earned: 126}), {lang: 'en'}),
    /^The courses you still need \(Course Z\) cannot be registered now/);
  // Every remaining course would pass the maximum.
  assert.match(why(make({eligible: [row('BIG'), row('A', {credits: 28})], earned: 98}), {list: [listed('A', 28)]}),
    /vượt 30 tín chỉ. Bạn bỏ bớt một môn/);
  assert.equal(why(null), '');
  assert.equal(why({...last, can_plan: false}), '');
}
console.log('recommendation chat refusals: OK');

/* What the chat is for. */
for (const lang of ['vi', 'en']) {
  const message = chat.scopeMessage(lang);
  assert.deepEqual([message.who, message.local, message.link, message.items.length, message.quiet.length],
    ['bot', true, 'lookup', 4, 2]);
  assert.ok(chat.scopeSummary(lang) && message.text);
}
assert.notEqual(chat.scopeMessage('vi').text, chat.scopeMessage('en').text);
for (const text of ['bạn làm được gì', 'Bạn làm được những gì vậy?', 'bạn giúp được gì', 'giúp gì được', 'bạn có thể làm gì cho tôi',
  'tôi hỏi được gì', 'help', 'Help me', 'What can you do?', 'what can this do']) assert.ok(chat.asksScope(text), text);
for (const text of ['làm sao bây giờ', 'bỏ môn', 'giúp tôi đổi môn', 'help me swap a course', 'tối đa 16 tín chỉ', '']) {
  assert.ok(!chat.asksScope(text), text);
}
console.log('recommendation chat scope: OK');

/* A course taken in the same term as its prerequisite, and required courses that wait for another one. */
{
  const need = code => [{kind: 'missing_prerequisites', missing_prerequisites: [[code]]}];
  const row = (code, extra = {}) => ({code, name: `Môn ${code}`, credits: 3, requirement_type: 'required', ...extra});
  const small = {courses: {eligible: [row('PRE')], blocked: [row('LATER', {reasons: need('PRE'), eligibility_basis: ''}),
    row('THESIS', {name: 'Khóa luận tốt nghiệp', requirement_type: 'graduation', reasons: need('PRE')})]},
    progress: {total: {earned_credits: 0, required_credits: 120}}, selections: {}};
  const together = course('LATER', {studied_with: ['PRE']});
  const at = list => ({board: small, settings: chat.defaultSettings(), studying: [], list, own: [], options: null, lang: 'vi'});
  const both = at([course('PRE'), together]);
  assert.equal(chat.whyLine(together, both), 'Bắt buộc, bạn chưa học. Học cùng kỳ với Môn PRE, bạn kiểm tra lại khi đăng ký');
  assert.equal(chat.aheadNote(both, 'LATER'), '', 'one remark for one fact');
  // The prerequisite is taken out: no more "same term", and the usual study-ahead remark.
  const alone = at([together]);
  assert.doesNotMatch(chat.whyLine(together, alone), /cùng kỳ/);
  assert.match(chat.aheadNote(alone, 'LATER'), /thường học sau Môn PRE/);
  const kept = chat.packState({...chat.freshState(), list: [together]});
  assert.deepEqual(kept.list[0].studied_with, ['PRE']);
  const note = chat.firstMessage({...at([course('PRE')]), board: {...small, courses: {eligible: [row('PRE')],
    blocked: small.courses.blocked}}, settings: {...chat.defaultSettings(), credits: 16, creditsTouched: true}}, {});
  assert.match(note.quiet.join('\n'), /Môn LATER thường học sau Môn PRE/);
  assert.doesNotMatch(note.quiet.join('\n'), /Khóa luận/);
}
