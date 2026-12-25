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
assert.deepEqual(chat.questionOrder(base), ['studying', 'track', 'priority', 'credits', 'topics', 'orientation']);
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
assert.deepEqual(chat.questionSpec('credits', ctx({board: narrow})).options.map(o => o.id), ['14']);
assert.equal(chat.questionSpec('nothing', base), null);

/* Answers. */
const apply = (from, kind, value, extra) => chat.applyAnswer(from, kind, value, ctx(extra));
const start = chat.defaultSettings();
const light = apply(start, 'priority', 'light');
assert.deepEqual([light.priority, light.light, light.credits, light.creditsTouched], ['balanced', true, 14, true]);
assert.equal(start.light, false, 'input untouched');
assert.deepEqual([apply(light, 'credits', 17).light, apply(light, 'credits', '18').light], [true, false]);
assert.deepEqual([apply(start, 'credits', 99).credits, apply(start, 'credits', 2).credits, apply(start, 'credits', 'x').credits], [25, 14, 16]);
assert.equal(apply(start, 'credits', 18, {board: narrow}).credits, 14);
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
assert.deepEqual(chat.settingsPhrases(settings({priority: 'direction', topics: ['databases'], orientation: 'practice'}),
  ['orientation', 'topics', 'credits', 'priority'], base), ['học sát hướng', '16 tín chỉ', 'cơ sở dữ liệu', 'thực hành']);
assert.deepEqual(chat.settingsPhrases(light, ['priority'], base), ['học nhẹ', '14 tín chỉ']);

/* Requests. */
const extra = {removed: ['B'], cohort: '68', thesisMinGpa4: 2.7};
const plain = chat.listPayload(ctx({own: ['E1', 'NEXT', 'B']}), extra);
assert.deepEqual(plain.pinned_course_codes, ['E1']);
assert.deepEqual(plain.excluded_course_codes, ['B']);
assert.deepEqual(plain.form_input, {values: {workload: null, target_credits: 16, interest_topics: [], orientation: null},
  explicit_fields: []});
const chosen = chat.listPayload(ctx({studying: ['A'], lang: 'en',
  settings: {...light, topics: ['statistics'], orientation: 'practice'}}), extra);
assert.deepEqual(chosen.form_input.values, {workload: 'light', target_credits: 14, interest_topics: ['statistics'], orientation: 'practice'});
assert.deepEqual(chosen.form_input.explicit_fields, ['target_credits', 'interest_topics', 'orientation', 'workload']);
assert.deepEqual([chosen.max_credits, chosen.language, chosen.in_progress_course_codes], [14, 'en', ['A']]);
assert.equal(chat.listPayload(ctx({settings: settings({credits: 1})}), extra).max_credits, 14);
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
assert.equal(chat.whyLine(course('NEXT'), ctx({studying: ['A']})), 'Bắt buộc, bạn chưa học; cần qua Môn A đang học');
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
assert.ok(chat.whyDetails(course('B'), base).includes('Phải qua môn này mới học được Môn TWO.'));
const taking = chat.whyDetails(course('E1'), ctx({studying: ['E2']}));
assert.ok(taking.some(line => line.includes('còn thiếu 3 tín chỉ')) && taking.some(line => line.includes('đã trừ 3 tín chỉ')));
assert.ok(!chat.whyDetails(course('NEXT'), ctx({studying: ['A']})).includes('Bạn đã đủ điều kiện tiên quyết để đăng ký.'));
const why = (code, extraCtx) => chat.notListedWhy(code, ctx(extraCtx));
assert.match(why('DONE'), /đã học/);
assert.match(why('A'), /đang có trong danh sách/);
assert.match(why('B', {studying: ['B']}), /đang học/);
assert.match(why('NEXT'), /cần học xong Môn A hoặc X trước.*cùng kỳ không thay được/);
assert.match(why('ZZZ'), /không thấy ZZZ/);
assert.match(why('OFF'), /chưa đăng ký được/);
assert.match(why('E3', {list: [course('E1'), course('E2')]}), /đã đủ tín chỉ/);
assert.match(why('B'), /học được kỳ tới.*các môn khác được chọn trước/);
assert.match(why('B', {removed: ['B']}), /bạn đã bỏ môn này/);
assert.match(why('NEXT', {lang: 'en'}), /same term does not count/);
assert.match(chat.explainOne('A', base).text, /^Môn A: Bắt buộc/);
const unlisted = chat.explainOne('B', base);
assert.match(unlisted.text, /các môn khác được chọn trước/);
assert.ok(unlisted.items.length > 1);
for (const code of ['NEXT', 'ZZZ', 'DONE']) {
  assert.deepEqual(chat.explainOne(code, base), {who: 'bot', text: why(code)});
}

/* Replies, both languages. */
for (const lang of ['vi', 'en']) {
  const at = ctx({lang});
  const messages = [chat.firstMessage(at, {answered: ['studying']}), chat.firstMessage(ctx({lang, list: []}), {}),
    chat.recomputedMessage(at, {before: [course('B')], reason: ''}), chat.swapped(at, course('B'), course('A')),
    chat.dropped(at, course('B')), chat.added(at, course('E1')), chat.kept(at, course('A'), true),
    chat.kept(at, course('A'), false), chat.undone(at, 'Đã bỏ Môn A'), chat.explainAll(at),
    chat.explainAll(ctx({lang, list: []})), chat.explainOne('A', at), chat.explainOne('NEXT', at), chat.resumed(at)];
  for (const message of messages) {
    assert.equal(message.who, 'bot');
    assert.ok((message.text || message.quiet?.length) && !('card' in message));
    assert.doesNotMatch(JSON.stringify(message), /!|undefined|NaN|\[object/);
  }
  assert.ok(chat.assumptionLine(at));
  assert.ok(chat.dockSummary(at));
}
const first = chat.firstMessage(base, {answered: []});
assert.equal(first.text, 'Kỳ tới bạn nên học 2 môn, 6 tín chỉ, trong đó có 1 môn bắt buộc bạn còn thiếu.');
assert.equal(first.quiet[0], 'Tổng là 6 tín chỉ, thấp hơn 10 so với mức mặc định 16, vì các môn còn chọn được cho kỳ tới không ghép được đúng 16.');
assert.equal(first.quiet.at(-1), 'Đang tính theo: Khóa luận tốt nghiệp. Bạn chưa cho biết các môn đang học, nên danh sách có thể có môn trùng.');
assert.equal(first.link, 'path');
const full = [course('A'), course('B'), course('E1'), course('E2'), course('F')];
const answered = chat.firstMessage(ctx({list: full, studying: ['X', 'Y'],
  settings: settings({creditsTouched: true, priority: 'direction'})}),
{answered: ['studying', 'priority', 'credits'], warnings: ['Cảnh báo riêng']});
assert.equal(answered.text, 'Theo câu trả lời của bạn (học sát hướng, 16 tín chỉ), kỳ tới bạn nên học 5 môn, 15 tín chỉ, trong đó có 3 môn bắt buộc.');
assert.deepEqual(answered.quiet, ['Tổng là 15 tín chỉ, thấp hơn 1 so với mức bạn chọn, vì các môn còn chọn được cho kỳ tới không ghép được đúng 16.',
  'Cảnh báo riêng', 'Đang tính theo: Khóa luận tốt nghiệp; giả định bạn qua 2 môn đang học.']);
assert.doesNotMatch(chat.firstMessage(ctx({list: [course('E1')]}), {}).text, /bắt buộc/);
assert.equal(chat.firstMessage(ctx({settings: settings({track: 't2'})}), {}).link, undefined, 'one path only');
assert.doesNotMatch(chat.assumptionLine(ctx({answered: ['studying']})), /chưa cho biết/);
assert.equal(chat.assumptionLine(ctx({board: null, settings: chat.defaultSettings()})), '');
assert.ok(chat.firstMessage(ctx({settings: settings({topics: ['databases']})}), {}).quiet
  .includes('Chưa có môn nào trong danh sách khớp với chủ đề hoặc kiểu học bạn chọn.'));
const redo = chat.recomputedMessage(base, {before: [course('A'), course('B')], reason: 'Bảng điểm đã thay đổi.',
  warnings: ['Không giữ được FAIL vì trùng nhóm', 'Khác'], notKept: [course('FAIL')]});
assert.equal(redo.text, 'Bảng điểm đã thay đổi. Tôi tính lại theo: cân bằng các yếu tố, 16 tín chỉ. Thêm: Môn E1. Bỏ: Môn B.');
assert.equal(redo.quiet[0], 'Môn B là môn bắt buộc, bạn vẫn phải học ở kỳ sau.');
assert.deepEqual(redo.quiet.slice(1, 3), ['Không giữ được môn bạn chọn: Môn FAIL.', 'Không giữ được FAIL vì trùng nhóm']);
assert.equal(redo.quiet.filter(line => line.includes('trùng nhóm')).length, 1);
const still = chat.recomputedMessage(base, {before: base.list});
assert.match(still.text, /^Tôi tính lại theo:.*không thay đổi/);
for (const message of [redo, chat.swapped(base, course('B'), course('E1')), chat.dropped(base, course('B')),
  chat.added(base, course('E1')), chat.undone(base, 'Đã bỏ Môn B')]) assert.ok(!('line' in message), 'the controller owns the trace');
assert.match(chat.dropped(base, course('B')).text, /còn 2 môn, 6 tín chỉ.*môn bắt buộc/);
assert.match(chat.swapped(ctx({list: [course('A')]}), course('E1'), course('A')).quiet.join(' '), /vẫn còn thiếu 6/);
assert.equal(chat.undone(base, 'Đã bỏ Môn B').text, 'Đã hoàn tác. Danh sách trở lại 2 môn, 6 tín chỉ.');
assert.equal(chat.explainAll(base).items.length, 2);
assert.deepEqual(chat.resumed(base), {who: 'bot', resumed: true, local: true,
  quiet: ['Tiếp tục cuộc trò chuyện trước. Danh sách đang có 2 môn, 6 tín chỉ.']});

/* Live list. */
const card = chat.cardView(ctx({own: ['A'], studying: ['B'], list: [course('A'), course('TWO')]}), c => c.code === 'A' ? 'unavailable' : null);
assert.deepEqual([card.title, card.total, card.empty], ['Danh sách kỳ tới', '2 môn · 6 tín chỉ', '']);
assert.deepEqual([card.rows[0].meta, card.rows[0].kept, card.rows[1].kept], ['A · 3 tín chỉ', true, false]);
assert.match(card.rows[0].warn, /chưa lưu được/);
assert.match(card.rows[1].warn, /Giả định bạn qua Môn B/);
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
console.log('recommendation chat model checks passed');
