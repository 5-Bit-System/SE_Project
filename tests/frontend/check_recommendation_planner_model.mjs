import assert from 'node:assert/strict';
import * as model from '../../app/static/recommendation-planner-model.mjs';

const row = (code, extra = {}) => ({code, name: `Môn ${code}`, credits: 3, counted_in_total: true, groups: [], reasons: [], ...extra});
const needs = (...clauses) => [{kind: 'missing_prerequisites', missing_prerequisites: clauses}];
const group = {id: 'g', name: 'Nhóm', required_credits: 3, earned_credits: 0};
const board = {program_id: 'p', context_revision: 'r', plan_basis: 'b', can_plan: true, courses: {
  completed: [row('DONE')],
  eligible: [row('A'), row('G1', {groups: [group]}), row('G2', {groups: [group]}),
    row('LATER', {eligibility_basis: 'study_ahead', planning_eligible: false, prerequisite_clauses: [['A']]}),
    row('REVIEW', {planning_eligible: false})],
  blocked: [row('NEXT', {reasons: needs(['A', 'X'])}), row('CHAIN', {reasons: needs(['NEXT'])}),
    row('OTHER', {reasons: [{kind: 'track_mismatch'}]}),
    row('INTERN', {strict_prerequisites: true, reasons: needs(['A'])})],
}};

// Availability follows the rules the server applies on save.
const blocker = (code, options) => model.addBlocker(board, code, options);
assert.equal(blocker('A'), null);
assert.equal(blocker('NEXT'), null, 'the student may study ahead');
assert.equal(blocker('LATER'), null);
assert.equal(blocker('INTERN'), 'prerequisite');
assert.equal(blocker('INTERN', {others: ['A']}), 'prerequisite', 'a course of the same plan never unlocks');
assert.equal(blocker('INTERN', {studying: ['A']}), null, 'studied now');
assert.equal(blocker('NEXT', {studying: ['A']}), null);
assert.equal(blocker('LATER', {studying: ['A']}), null);
assert.equal(blocker('A', {studying: ['A']}), 'studying');
assert.equal(blocker('A', {others: ['A']}), 'listed');
assert.equal(blocker('DONE'), 'done');
assert.equal(blocker('REVIEW'), 'unavailable');
assert.equal(blocker('OTHER'), 'unavailable');
assert.equal(blocker('G2', {others: ['G1']}), 'group_full');
assert.equal(model.fullGroupCode(board, ['G1', 'G2']), 'G2');
assert.equal(model.addBlocker({...board, can_plan: false}, 'A'), 'unavailable');
assert.deepEqual(model.studyingCandidates(board).map(course => course.code),
  ['A', 'G1', 'G2', 'REVIEW', 'LATER', 'NEXT', 'CHAIN', 'INTERN']);
assert.deepEqual(model.unmetClauses(board, 'INTERN'), [['A']]);
assert.deepEqual(model.unmetClauses(board, 'INTERN', ['A']), []);
assert.deepEqual(model.assumedInProgress(board, ['CHAIN'], ['NEXT', 'A']).sort(), ['A', 'NEXT']);
assert.deepEqual(model.unlockedBy(board, 'A').map(course => course.code).sort(), ['INTERN', 'LATER', 'NEXT']);

// The visible reason counts what the group lacks after the courses taken now.
assert.deepEqual(model.groupNeed(board, {code: 'G1'}), {id: 'g', name: 'Nhóm', name_en: null, credits: 3, taking: 0});
assert.equal(model.groupNeed(board, {code: 'G1'}, ['G2']), null);
assert.equal(model.groupNeed(board, {code: 'A'}), null);

// A swap to another group says what the old group still lacks.
const wide = {id: 'w', name: 'Rộng', required_credits: 9, earned_credits: 0};
const swapBoard = {courses: {eligible: [row('W1', {groups: [wide]}), row('W2', {groups: [wide]}), row('W3', {groups: [wide]}),
  row('X1', {groups: [group]}), row('A')]}};
const short = (next, {list = ['W1'], studying = [], type = 'elective'} = {}) => model.shortAfterSwap(swapBoard,
  {code: 'W1', requirement_type: type}, {code: next}, {studying, list: list.map(code => ({code}))});
assert.equal(short('W2'), null, 'same group');
assert.deepEqual(short('X1'), {name: 'Rộng', name_en: null, credits: 9});
assert.deepEqual(short('A', {list: ['W1', 'W2']}), {name: 'Rộng', name_en: null, credits: 6}, 'other listed course counts');
assert.deepEqual(short('X1', {list: ['W1', 'W2'], studying: ['W3']}), {name: 'Rộng', name_en: null, credits: 3});
// The English group name is passed on when the board has one.
const named = {...wide, name_en: 'Wide'};
const namedBoard = {courses: {eligible: [row('W1', {groups: [named]}), row('A')]}};
assert.equal(model.groupNeed(namedBoard, {code: 'W1'}).name_en, 'Wide');
assert.equal(model.shortAfterSwap(namedBoard, {code: 'W1', requirement_type: 'elective'}, {code: 'A'}).name_en, 'Wide');
assert.equal(model.shortAfterSwap({courses: {eligible: [row('S', {groups: [group]}), row('T', {groups: [group]}), row('A')]}},
  {code: 'S', requirement_type: 'elective'}, {code: 'A'}, {list: [{code: 'S'}, {code: 'T'}]}), null, 'other listed course fills the gap');
assert.equal(short('X1', {type: 'required'}), null, 'required course');
assert.equal(model.shortAfterSwap(swapBoard, {code: 'A', requirement_type: 'elective'}, {code: 'X1'}), null, 'unknown group');

// NEXT accepts A or X, CHAIN only NEXT: only the second may be called a must.
const waits = code => model.waitingFor(board, code, model.unlockedBy(board, code)).map(item => [item.code, item.only]);
assert.deepEqual(waits('NEXT'), [['CHAIN', true]]);
assert.deepEqual(waits('A'), [['LATER', true], ['INTERN', true], ['NEXT', false]]);
assert.deepEqual(model.waitingFor(board, 'A', [{code: 'UNKNOWN'}]).map(item => item.only), [false]);
// Peers are the courses of the group that could really be taken instead.
const peers = options => model.groupPeers(board, 'G1', 'g', options).map(course => course.code);
assert.deepEqual(peers(), ['G2']);
assert.deepEqual(peers({studying: ['G2']}), []);
assert.deepEqual(peers({list: [{code: 'G2'}]}), []);
assert.deepEqual([true, false, undefined, 'yes'].map(value => model.toCourse({code: 'A', fits_direction: value}, board).fits_direction), [true, false, null, null]);

assert.equal(model.listedInGroup(board, 'g', [{code: 'G1'}, {code: 'A'}, {code: 'UNKNOWN'}]), 3);
assert.equal(model.listedInGroup(board, 'g', []), 0);

// Edits change one course and keep what undo needs untouched.
const list = [model.toCourse({code: 'A', reason: 'long'}, board), model.toCourse({code: 'G1'}, board)];
assert.equal(list[0].reason, undefined);
const before = {list, own: [], removed: []};
const swapped = model.swapCourse(before, 'A', model.toCourse({code: 'G2'}, board));
assert.deepEqual([swapped.list.map(c => c.code), swapped.own, swapped.removed], [['G2', 'G1'], ['G2'], ['A']]);
const dropped = model.dropCourse(swapped, 'G2');
assert.deepEqual([dropped.list.map(c => c.code), dropped.own, dropped.removed], [['G1'], [], ['A', 'G2']]);
const added = model.addCourse(dropped, list[0]);
assert.deepEqual([added.list.map(c => c.code), added.own, added.removed], [['G1', 'A'], ['A'], ['G2']]);
assert.deepEqual(before.list.map(c => c.code), ['A', 'G1']);
assert.equal(model.totalCredits(added.list), 6);
assert.deepEqual(model.listDiff(list, added.list).added, []);
assert.deepEqual(model.listDiff(list, dropped.list).removed.map(c => c.code), ['A']);

// Settings and payloads.
assert.deepEqual(model.creditRange(127), {min: 10, max: 30, usualMin: 11, usualMax: 23});
assert.deepEqual(model.creditRange(undefined), {min: 10, max: 30, usualMin: null, usualMax: null});
assert.deepEqual([17, 18, 21].map(model.workloadFor), ['light', 'moderate', 'heavy']);
assert.deepEqual(model.previousTerm({year: 2026, semester: 2}), {year: 2026, semester: 1});
assert.deepEqual(model.previousTerm({year: 2026, semester: 1}), {year: 2025, semester: 2});
const paths = [{id: 'courses'}, {id: 'thesis'}];
assert.equal(model.recommendedPath(paths, 3.4), 'thesis');
assert.equal(model.recommendedPath(paths, 2.1), 'courses');
assert.equal(model.recommendedPath(paths, null), 'courses');
const settings = {direction: 'ai', track: '', path: 'thesis', credits: 18, creditsTouched: false, priority: 'direction'};
const context = {settings, cohort: '68', studying: ['A'], own: ['G1'], removed: ['G2'], list, thesisMinGpa4: 2.7, language: 'vi'};
const generate = model.generatePayload(board, context);
assert.deepEqual(Object.keys(generate.variants), ['direction']);
assert.equal(generate.primary_variant, 'direction');
assert.deepEqual([generate.in_progress_course_codes, generate.pinned_course_codes, generate.excluded_course_codes], [['A'], ['G1'], ['G2']]);
assert.deepEqual(generate.form_input.values.interest_topics, ['artificial_intelligence']);
const swap = model.alternativesPayload(board, context, {replace: 'G1'});
assert.deepEqual([swap.replace_code, swap.count, swap.course_codes, swap.pinned_course_codes], ['G1', 3, ['A', 'G1'], undefined]);
assert.equal(model.alternativesPayload(board, context, {fill: 3}).fill_credits, 3);

// The student never picks a workload, so none is sent and a credit step changes only credits.
const credit = credits => {
  const at = {...context, settings: {...settings, credits}};
  return [model.generatePayload(board, at), model.alternativesPayload(board, at, {replace: 'G1'})];
};
for (const credits of [14, 17, 18, 20, 21, model.creditRange(undefined).max, 30]) {
  for (const payload of credit(credits)) {
    assert.equal(payload.form_input.values.workload, null, `workload at ${credits}`);
    assert.ok(!payload.form_input.explicit_fields.includes('workload'), `explicit workload at ${credits}`);
    assert.deepEqual([payload.max_credits, payload.form_input.values.target_credits], [credits, credits]);
  }
}
const withoutCredits = ({max_credits, form_input: {values: {target_credits, ...values}, ...form}, ...rest}) =>
  ({...rest, form_input: {...form, values}});
credit(17).forEach((payload, i) => assert.deepEqual(withoutCredits(payload), withoutCredits(credit(18)[i])));

// Choices the student did make stay explicit.
const explicit = extra => {
  const at = {...context, settings: {...settings, ...extra}};
  return [model.generatePayload(board, at), model.alternativesPayload(board, at, {fill: 3})]
    .map(payload => payload.form_input);
};
for (const form of explicit({})) assert.deepEqual(form.explicit_fields, ['interest_topics']);
for (const form of explicit({creditsTouched: true})) {
  assert.deepEqual(form.explicit_fields, ['target_credits', 'interest_topics']);
}
for (const form of explicit({direction: 'research'})) {
  assert.deepEqual([form.explicit_fields, form.values.orientation], [['orientation'], 'research']);
}

const term = {year: 2026, semester: 2};
const save = model.savePayload(board, {settings, list: [model.toCourse({code: 'NEXT'}, board)], studying: ['A'], term, title: 't'});
assert.deepEqual([save.course_codes, save.in_progress_course_codes, save.max_credits, save.expected_basis], [['NEXT'], ['A'], 18, 'b']);
assert.notEqual(model.planSignature(save), model.planSignature({...save, course_codes: ['A']}));

console.log('recommendation planner model checks passed');

// "Thay thế khóa luận" is not the thesis: a low GPA gets the replacement courses, a good one the thesis.
{
  const real = [{id: 'V.3.1', name: 'Khóa luận tốt nghiệp'}, {id: 'V.3.2', name: 'Các học phần thay thế khóa luận'}];
  assert.deepEqual(real.map(model.isThesisPath), [true, false]);
  assert.equal(model.recommendedPath(real, 2.0), 'V.3.2');
  assert.equal(model.recommendedPath([...real].reverse(), 3.5), 'V.3.1');
  assert.deepEqual(model.toCourse({code: 'X', name: 'X', credits: 3, studied_with: ['Y', 1, '']}, null).studied_with, ['Y']);
  assert.ok(!('studied_with' in model.toCourse({code: 'X', name: 'X', credits: 3, studied_with: 'Y'}, null)));
}
