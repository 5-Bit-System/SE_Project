import assert from 'node:assert/strict';
import * as guide from '../../app/static/recommendation-chat-guide.mjs';

assert.deepEqual(['studying', 'track', 'path', 'priority', 'credits', 'topics', 'orientation'].map(k => guide.stepName(k, 'vi')),
  ['Đang học', 'Định hướng', 'Tốt nghiệp', 'Ưu tiên', 'Tín chỉ', 'Chủ đề', 'Kiểu học']);
assert.equal(guide.stepName('toString', 'vi'), '');

assert.deepEqual(guide.stepsView({order: ['studying', 'priority', 'credits', 'topics'], step: 'priority',
  answered: ['studying', 'priority', 'topics'], lang: 'vi'}).map(s => [s.kind, s.state, s.open]),
[['studying', 'done', true], ['priority', 'now', false], ['credits', 'todo', false], ['topics', 'done', true]]);
assert.deepEqual(guide.stepsView(), []);

const hint = (kind, id, extra = {}) => guide.optionHint(kind, id, {lang: 'vi', ...extra});
for (const id of ['graduation', 'direction', 'light', 'balanced']) {
  assert.ok(hint('priority', id));
  assert.ok(hint('priority', id, {lang: 'en'}));
  assert.notEqual(hint('priority', id), hint('priority', id, {lang: 'en'}));
}
assert.equal(hint('credits', '14', {remaining: 93}), 'Cần khoảng 7 kỳ để đủ tín chỉ');
assert.equal(hint('credits', '18', {remaining: 93}), 'Cần khoảng 6 kỳ để đủ tín chỉ');
assert.equal(hint('credits', '18', {remaining: 18, lang: 'en'}), 'About 1 term to finish your credits');
for (const remaining of [0, -3, NaN, null, undefined]) assert.equal(hint('credits', '16', {remaining}), '');
assert.equal(hint('topics', 'ai', {topicCounts: {ai: 4}}), '4 môn học được kỳ tới');
assert.equal(hint('orientation', 'theory', {orientationCounts: {theory: 1}, lang: 'en'}), '1 course you can take next term');
for (const [kind, id] of [['priority', 'x'], ['credits', 'x'], ['topics', 'ai'], ['orientation', 'theory'],
  ['track', 't1'], ['path', 'p'], ['studying', 'A'], ['nope', 'a']]) assert.equal(hint(kind, id), '');

const row = (code, extra = {}) => ({code, credits: 3, requirement_type: 'required', counted_in_total: true,
  groups: [], reasons: [], ...extra});
const board = {progress: {total: {earned_credits: 34, required_credits: 127}, selected_track_id: 't1',
  selected_graduation_path_id: 'p1'},
  courses: {completed: [row('DONE')], eligible: [row('A'), row('E', {requirement_type: 'elective'})],
    blocked: [row('B', {reasons: [{kind: 'missing_prerequisites'}]}), row('T', {reasons: [{kind: 'track_mismatch'}]}),
      row('P', {reasons: [{kind: 'graduation_path_mismatch'}]})]},
  selections: {tracks: [{id: 't1', choice_group_ids: ['g1']}], paths: [{id: 'p1', course_codes: ['A']}]}};
const facts = guide.knownFacts({board, credits: 16, lang: 'vi'});
assert.deepEqual(facts.map(f => [f.id, f.value]), [['earned', '34/127 tín chỉ'], ['required', '2 môn'],
  ['terms', 'Khoảng 6 kỳ nếu học 16 tín chỉ mỗi kỳ']]);
assert.equal(facts[0].part, 34 / 127);
// A course being studied now is neither missing nor part of what is left to plan.
assert.deepEqual(guide.knownFacts({board, credits: 16, studying: ['A'], lang: 'vi'}).map(f => [f.id, f.value]),
  [['earned', '34/127 tín chỉ'], ['required', '1 môn'], ['terms', 'Khoảng 6 kỳ nếu học 16 tín chỉ mỗi kỳ']]);
assert.equal(guide.creditsLeft(board, ['A', 'E', 'DONE', 'nope']), 87);
assert.ok(Number.isNaN(guide.creditsLeft({}, [])));
const ids = value => guide.knownFacts({board: value, credits: 16, lang: 'en'}).map(f => f.id);
assert.deepEqual(ids({...board, progress: {...board.progress, selected_graduation_path_id: null}}), ['earned', 'terms']);
assert.deepEqual(ids({...board, progress: {...board.progress, selected_track_id: null},
  courses: {...board.courses, eligible: [row('A', {groups: [{id: 'g1'}]})]}}), ['earned', 'terms']);
assert.deepEqual(ids({progress: {total: {earned_credits: 130, required_credits: 127}}}), ['earned']);
assert.equal(guide.knownFacts({board: {progress: {total: {earned_credits: 130, required_credits: 127}}}})[0].part, 1);
for (const odd of [null, undefined, 5, 'x', {}, {progress: null, courses: null},
  {courses: {eligible: [null], blocked: 3}}, {courses: {eligible: [null], blocked: [{}]}}]) {
  assert.deepEqual(guide.knownFacts({board: odd, credits: 0, lang: 'vi'}), []);
}
assert.deepEqual(guide.knownFacts(), []);

assert.deepEqual(guide.answersView({answered: ['priority', 'topics', 'zzz'], lang: 'vi',
  labelOf: kind => kind === 'priority' ? 'Cân bằng' : ''}), [{kind: 'priority', label: 'Ưu tiên', value: 'Cân bằng'}]);
assert.deepEqual(guide.answersView(), []);

/* The thesis waits for a term of its own: 22 left are 15 of ordinary courses and 7 of thesis. */
{
  const kl = row('KL', {name: 'Khóa luận tốt nghiệp', requirement_type: 'graduation', credits: 7});
  const at = (codes, earned) => ({progress: {total: {earned_credits: earned, required_credits: 135},
    selected_track_id: 't1', selected_graduation_path_id: 'p'},
    courses: {eligible: [...codes.map(code => row(code)), kl], blocked: []},
    selections: {paths: [{id: 'p', course_codes: ['KL']}]}});
  const last = at(['A', 'B', 'C', 'D', 'E'], 113);
  const thesis = guide.thesisPlan(last, []);
  assert.deepEqual([thesis.left ?? 22, thesis.credits, thesis.rest, thesis.held], [22, 7, 15, true]);
  const terms = credits => guide.knownFacts({board: last, credits, lang: 'vi'}).find(fact => fact.id === 'terms').value;
  assert.deepEqual([10, 15, 24, 30].map(terms), [3, 2, 2, 2].map((count, i) =>
    `Khoảng ${count} kỳ nếu học ${[10, 15, 24, 30][i]} tín chỉ mỗi kỳ`));
  const sentence = 'Bạn còn 22 tín chỉ, trong đó khóa luận 7 để riêng kỳ cuối, nên kỳ tới chỉ xếp khoảng 15.';
  assert.deepEqual([10, 15, 24, 30].map(n => hint('credits', String(n), {remaining: 22, thesis})),
    ['Cần khoảng 3 kỳ để đủ tín chỉ', 'Cần khoảng 2 kỳ để đủ tín chỉ', sentence, sentence]);
  // At most one other course is left beside the thesis: one term.
  const single = at(['A'], 125);
  assert.equal(guide.thesisPlan(single, []).held, false);
  assert.equal(guide.knownFacts({board: single, credits: 30, lang: 'vi'}).find(fact => fact.id === 'terms').value,
    'Khoảng 1 kỳ nếu học 30 tín chỉ mỗi kỳ');
  assert.equal(hint('credits', '30', {remaining: 10}), 'Bạn chỉ còn 10 tín chỉ, nên kỳ tới chỉ xếp khoảng 10.');
  // Unknown data, or a thesis being written now: nothing is held back.
  assert.equal(guide.thesisPlan(last, ['KL']), null);
  assert.equal(guide.thesisPlan({...last, selections: {}}, []), null);
  assert.equal(guide.thesisPlan(null, []), null);
}
console.log('recommendation chat guide checks passed');

/* Total left, in progress and left to plan always add up; a course outside the total is not counted. */
{
  const at = {progress: {total: {earned_credits: 107, required_credits: 129}}, courses: {
    eligible: [row('A', {credits: 8}), row('PE', {counted_in_total: false})], blocked: [row('B', {credits: 7})]}};
  assert.deepEqual(guide.creditBreakdown(at, ['A', 'B', 'PE']), {total: 22, taking: 15, plan: 7});
  assert.deepEqual(guide.creditBreakdown(at, []), {total: 22, taking: 0, plan: 22});
}
