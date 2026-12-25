import assert from 'node:assert/strict';
import {comparePlans, constrainRecommendations, creditLimits, creditsForWorkload,
  defaultGraduationGoal, defaultTerm, estimateRemainingTerms, explainPayload, graduationWindow,
  normalizePlanExplanation, recommendationPayload, splitWarnings, validGraduationGoal, variantsPayload} from '../../app/static/recommendation-model.mjs';

const group = {id: 'elective', required_credits: 3, earned_credits: 0};
const course = (code, credits = 3, extra = {}) => ({code, credits, name: `Catalog ${code}`, groups: [], counted_in_total: true, ...extra});
const board = {program_id: 'invented', courses: {eligible: [course('A'), course('B', 3, {groups: [group]}),
  course('C', 3, {groups: [group]}), course('EXCLUDED', 2, {counted_in_total: false}),
  course('FOLLOW', 3, {planning_eligible: false, eligibility_basis: 'study_ahead', prerequisite_clauses: [['A']]})]}};
const answers = {credits: 20, directionLabel: 'Invented interest', goal: 'Invented goal', workload: 'moderate', track: '', path: ''};
const payload = recommendationPayload(board, answers, 'balanced', 'invented-revision');
assert.equal(payload.max_credits, 20);
assert.equal(payload.expected_revision, 'invented-revision');
assert.equal(payload.form_input.values.target_credits, 20);
assert.equal(payload.preference, undefined);
assert.equal(payload.form_input.values.course_type, undefined);
assert.equal(payload.form_input.values.workload, 'moderate');
assert.ok(payload.ranking_weights.workload > 0);
assert.equal(payload.selected_track_id, null);
assert.equal(payload.passed_course_codes, undefined);
assert.equal(payload.owner, undefined);
assert.notDeepEqual(payload.ranking_weights, recommendationPayload(board, answers, 'direction', 'invented-revision').ranking_weights);
const graduation = recommendationPayload(board, answers, 'graduation', 'invented-revision');
assert.ok(graduation.ranking_weights.course_type > payload.ranking_weights.course_type);
for (const variant of ['balanced', 'graduation', 'direction']) {
  const request = recommendationPayload(board, answers, variant, 'invented-revision');
  assert.ok(Math.abs(Object.values(request.ranking_weights).reduce((sum, value) => sum + value, 0) - 1) < 1e-9);
}
for (const credits of [0, 31, 2.5, NaN]) assert.throws(() => recommendationPayload(board, {...answers, credits}, 'balanced', 'revision'));
for (const [workload, min, max] of [['light', 14, 17], ['moderate', 18, 20], ['heavy', 21, 30]]) {
  assert.deepEqual(creditLimits(workload), {min, max});
  for (const credits of [min, max]) assert.equal(recommendationPayload(board, {...answers, workload, credits}, 'balanced', 'revision').max_credits, credits);
  for (const credits of [min - 1, max + 1, min + .5]) assert.throws(() => recommendationPayload(board, {...answers, workload, credits}, 'balanced', 'revision'));
}
assert.equal(creditsForWorkload('light', 20), 17);
assert.equal(creditsForWorkload('heavy', 17), 21);
assert.equal(creditsForWorkload('moderate', 30), 20);
assert.throws(() => creditLimits('unknown'));
assert.throws(() => creditLimits('toString'));
const now = new Date(2026, 10, 4);
for (const cohort of ['K68', 'k 68', '68', 68, '2023']) {
  assert.deepEqual(graduationWindow(cohort, now), {cohort: 68, admissionYear: 2023, lastYear: 2028, years: [2026, 2027, 2028]});
}
assert.deepEqual(graduationWindow('K67', now).years, [2026, 2027]);
assert.deepEqual(graduationWindow('K69', now).years, [2026, 2027, 2028, 2029]);
assert.deepEqual(graduationWindow('K68', new Date(2029, 8, 1)).years, []);
assert.deepEqual(graduationWindow('K68', new Date(2027, 0, 1)).years, [2026, 2027, 2028]);
for (const missing of ['', null, 'unknown', 'K66', 'K79', '2099']) assert.equal(graduationWindow(missing, now).admissionYear, null);
assert.equal(validGraduationGoal('K68', 2028, 2, now), true);
assert.equal(validGraduationGoal('K68', 2029, 2, now), false);
assert.equal(validGraduationGoal('K68', 2028, 3, now), false);
const response = {recommendations: ['EXCLUDED', 'FOREIGN', 'FOLLOW', 'A', 'A', 'B', 'C'].map(code => ({code, credits: 99, name: '<img>', reason: 'Synthetic reason'}))};
const result = constrainRecommendations(response, board, 20);
assert.deepEqual(result.rows.map(row => row.code), ['A', 'B']);
assert.equal(result.credits, 6);
assert.equal(result.rows[0].name, 'Catalog A');
assert.deepEqual(constrainRecommendations(response, board, 3).rows.map(row => row.code), ['A']);
assert.deepEqual(comparePlans({rows: [course('A'), course('B')]}, {rows: [course('B'), course('C')]}),
  {shared: ['B'], leftOnly: ['A'], rightOnly: ['C']});
assert.deepEqual(board.courses.eligible[1].groups[0], group);
assert.equal(response.recommendations[0].credits, 99);
console.log('Recommendation model: source-owned payload, bounds, budget, quotas, excluded/conditional/duplicate rows and real comparison passed');

const software = recommendationPayload(board, {...answers, direction: 'software', directionLabel: 'Phần mềm', confirmedWorkload: true}, 'balanced', 'revision');
const english = recommendationPayload(board, {...answers, direction: 'software', directionLabel: 'Software', confirmedWorkload: true}, 'balanced', 'revision');
assert.deepEqual(software.form_input, english.form_input);
assert.deepEqual(software.form_input.values.interest_topics, ['software_engineering']);
assert.ok(software.form_input.explicit_fields.includes('workload'));
assert.ok(!software.form_input.explicit_fields.includes('target_credits'));
assert.ok(software.ranking_weights.orientation > 0 && software.ranking_weights.difficulty > 0);
assert.equal(software.goal.includes('Phần mềm'), false);
assert.strictEqual(payload.include_narrative, false);
assert.strictEqual(recommendationPayload(board, answers, 'balanced', 'revision', {includeNarrative: true}).include_narrative, true);
assert.strictEqual(recommendationPayload(board, {...answers, includeNarrative: true}, 'balanced', 'revision').include_narrative, true);
assert.strictEqual(recommendationPayload(board, {...answers, includeNarrative: true}, 'balanced', 'revision', {includeNarrative: false}).include_narrative, false);

assert.equal(result.planExplanation, null);
const withExplanation = constrainRecommendations({
  ...response,
  plan_explanation: {
    headline: 'Đề xuất 2 môn (6 TC) — Cân bằng',
    bundle_rationale: 'Tổ hợp phù hợp cho A và B.',
    highlights: ['Ưu tiên A.', 'Bổ sung B.', 'Không chọn C vì vượt nhóm.'],
    caveats: ['Trạng thái mở lớp chưa xác minh.'],
    explanation_source: 'llm_grounded',
  },
}, board, 20);
assert.equal(withExplanation.planExplanation.explanation_source, 'llm_grounded');
assert.deepEqual(withExplanation.planExplanation.highlights, ['Ưu tiên A.', 'Bổ sung B.']);
assert.equal(normalizePlanExplanation({headline: '', bundle_rationale: 'Missing headline'}), null);
assert.equal(normalizePlanExplanation({
  headline: 'Đề xuất có FOREIGN',
  bundle_rationale: 'Không hợp lệ',
}, ['FOREIGN']), null);
assert.equal(constrainRecommendations({
  recommendations: [{code: 'FOREIGN', credits: 3}],
  plan_explanation: {headline: 'Hợp lệ', bundle_rationale: 'Có môn'},
}, board, 20).planExplanation, null);

const autumnNow = new Date(2026, 10, 17);
assert.deepEqual(defaultTerm(autumnNow), {year: 2026, semester: 2});
assert.deepEqual(defaultTerm(new Date(2027, 0, 15)), {year: 2026, semester: 2});
assert.deepEqual(defaultTerm(new Date(2026, 7, 15)), {year: 2026, semester: 1});
assert.deepEqual(defaultTerm(new Date(2027, 3, 15)), {year: 2027, semester: 1});
assert.deepEqual(defaultGraduationGoal('68', 22, 20, autumnNow), {targetYear: 2027, targetSemester: 1});
assert.deepEqual(defaultGraduationGoal('68', 10, 20, autumnNow), {targetYear: 2026, targetSemester: 2});
assert.deepEqual(defaultGraduationGoal('68', 117, 20, autumnNow), {targetYear: 2028, targetSemester: 2});
assert.equal(estimateRemainingTerms(2026, 2, autumnNow), 1);
assert.equal(estimateRemainingTerms(2027, 1, autumnNow), 2);
assert.equal(recommendationPayload(board, {...answers, confirmedDeadline: true, cohort: '68', targetYear: 2026, targetSemester: 1}, 'balanced', 'rev', {now: autumnNow}).target_remaining_terms, 1);
assert.equal(recommendationPayload(board, {...answers, confirmedDeadline: true, cohort: '68', targetYear: 2026, targetSemester: 2}, 'balanced', 'rev', {now: autumnNow}).target_remaining_terms, 1);
assert.equal(recommendationPayload(board, {...answers, confirmedDeadline: true, cohort: '68', targetYear: 2027, targetSemester: 1}, 'balanced', 'rev', {now: autumnNow}).target_remaining_terms, 2);
assert.equal(recommendationPayload(board, {...answers, confirmedDeadline: true, cohort: '68', targetYear: 2027, targetSemester: 2}, 'balanced', 'rev', {now: autumnNow}).target_remaining_terms, 3);

// An automatic suggestion never places a course in the same term as its prerequisite.
const coBoard = {
  program_id: 'co-test',
  courses: {
    eligible: [
      course('PRE', 3),
      course('DEP', 3, {planning_eligible: false, eligibility_basis: 'study_ahead', prerequisite_clauses: [['PRE']]}),
    ],
  },
};
const sameTerm = constrainRecommendations({
  credit_tolerance: 0,
  recommendations: [{code: 'DEP', credits: 3}, {code: 'PRE', credits: 3}],
  plan_explanation: {headline: 'Gợi ý DEP, PRE', bundle_rationale: 'Có DEP và PRE.'},
}, coBoard, 20);
assert.deepEqual(sameTerm.rows.map(row => row.code), ['PRE']);
assert.equal(sameTerm.credits, 3);
assert.deepEqual(sameTerm.omitted, ['DEP']);
assert.equal(sameTerm.planExplanation, null);
// The student's own choice (pinned) may be taken ahead of its prerequisite.
const chosenAhead = constrainRecommendations({credit_tolerance: 0,
  recommendations: [{code: 'DEP', is_pinned: true}, {code: 'PRE'}]}, coBoard, 20);
assert.deepEqual(chosenAhead.rows.map(row => row.code), ['DEP', 'PRE']);
assert.deepEqual(chosenAhead.assumedInProgress, []);
// An internship is refused until its prerequisite is passed or being studied, pinned or not.
const internBoard = {courses: {eligible: [course('PRE')], blocked: [course('INTERN', 3, {strict_prerequisites: true,
  reasons: [{kind: 'missing_prerequisites', missing_prerequisites: [['PRE']]}]})]}};
const pinnedIntern = {recommendations: [{code: 'INTERN', is_pinned: true}]};
assert.deepEqual(constrainRecommendations(pinnedIntern, internBoard, 20).rows, []);
assert.deepEqual(constrainRecommendations(pinnedIntern, internBoard, 20, ['PRE']).rows.map(row => row.code), ['INTERN']);

// A prerequisite in progress now counts for next term; the in-progress course is not planned again.
const studyingBoard = {
  courses: {
    eligible: [
      course('GT2', 4),
      course('GT3', 2, {planning_eligible: false, eligibility_basis: 'study_ahead', prerequisite_clauses: [['GT2']]}),
      course('NEEDS_BOTH', 3, {planning_eligible: false, eligibility_basis: 'study_ahead', prerequisite_clauses: [['GT2'], ['GT3']]}),
    ],
    blocked: [course('AFTER_GT2', 3, {reasons: [{kind: 'missing_prerequisites', missing_prerequisites: [['GT2']]}]}),
      course('OTHER_TRACK', 3, {reasons: [{kind: 'track_mismatch'}, {kind: 'missing_prerequisites', missing_prerequisites: [['GT2']]}]})],
  },
};
const followUps = {recommendations: ['GT2', 'GT3', 'NEEDS_BOTH', 'AFTER_GT2', 'OTHER_TRACK'].map(code => ({code}))};
const studying = constrainRecommendations(followUps, studyingBoard, 20, ['GT2']);
assert.deepEqual(studying.rows.map(row => row.code), ['GT3', 'AFTER_GT2']);
assert.deepEqual(studying.assumedInProgress, ['GT2']);
const notStudying = constrainRecommendations(followUps, studyingBoard, 20);
assert.deepEqual(notStudying.rows.map(row => row.code), ['GT2']);
assert.deepEqual(notStudying.assumedInProgress, []);

// Batch variantsPayload, explainPayload, and improvement/pin/match_score_pct preservation
const vp = variantsPayload(board, answers, 'invented-revision', {
  primaryVariant: 'graduation',
  includeNarrative: true,
  language: 'en',
  pinnedCourseCodes: ['A'],
  excludedCourseCodes: ['B'],
  thesisMinGpa4: 2.8,
});
assert.equal(vp.primary_variant, 'graduation');
assert.equal(vp.ranking_weights, undefined);
assert.equal(vp.include_narrative, true);
assert.equal(vp.language, 'en');
assert.deepEqual(vp.pinned_course_codes, ['A']);
assert.deepEqual(vp.excluded_course_codes, ['B']);
assert.equal(vp.thesis_min_gpa4, 2.8);
assert.equal(vp.expected_revision, 'invented-revision');
for (const variant of ['balanced', 'graduation', 'direction']) {
  assert.deepEqual(
    vp.variants[variant],
    recommendationPayload(board, answers, variant, 'invented-revision', {
      primaryVariant: 'graduation',
      includeNarrative: true,
      language: 'en',
      pinnedCourseCodes: ['A'],
      excludedCourseCodes: ['B'],
      thesisMinGpa4: 2.8,
    }).ranking_weights,
  );
}
assert.equal(variantsPayload(board, answers, 'invented-revision', {primaryVariant: 'unknown'}).primary_variant, 'balanced');

const ep = explainPayload(board, answers, 'balanced', 'invented-revision', ['A', 'A', 'B', '  '], {language: 'vi'});
assert.deepEqual(ep.course_codes, ['A', 'B']);
assert.equal(ep.include_narrative, true);
assert.equal(ep.language, 'vi');
assert.deepEqual(ep.ranking_weights, recommendationPayload(board, answers, 'balanced', 'invented-revision').ranking_weights);

const impBoard = {
  program_id: 'imp-test',
  courses: {
    completed: [course('IMP', 3, {groups: [group]}), course('COMP_NO', 3)],
    eligible: [course('B', 3, {groups: [group]}), course('C', 3, {groups: [group]})],
  },
};
const impResult = constrainRecommendations({
  credit_tolerance: 0,
  recommendations: [
    {code: 'IMP', credits: 3, is_improvement: true, match_score_pct: 91, is_pinned: true},
    {code: 'COMP_NO', credits: 3, is_improvement: false, match_score_pct: 70},
    {code: 'B', credits: 3, match_score_pct: 88, is_pinned: false},
    {code: 'C', credits: 3, match_score_pct: 60},
  ],
}, impBoard, 9);
assert.deepEqual(impResult.rows.map(row => row.code), ['IMP', 'B']);
assert.equal(impResult.credits, 6);
assert.equal(impResult.rows[0].match_score_pct, 91);
assert.equal(impResult.rows[0].is_pinned, true);
assert.equal(impResult.rows[0].is_improvement, true);
assert.equal(impResult.rows[1].match_score_pct, 88);
assert.equal(impResult.rows[1].is_pinned, false);
assert.equal('is_improvement' in impResult.rows[1], false);
assert.ok(impResult.omitted.includes('COMP_NO') && impResult.omitted.includes('C'));
console.log('Recommendation model: variantsPayload, explainPayload, improvement quota exemption & match_score_pct/pin preservation passed');

// Term credit frame: the heavy choice is capped at floor(3/2 * total / 8) when the total is known.
for (const [total, high] of [[127, 23], [129, 24], [132, 24], [135, 25]]) {
  assert.deepEqual(creditLimits('heavy', total), {min: 21, max: high});
  assert.equal(creditsForWorkload('heavy', 30, total), high);
  assert.deepEqual(creditLimits('moderate', total), {min: 18, max: 20});
}
for (const unknown of [null, undefined, 0]) assert.deepEqual(creditLimits('heavy', unknown), {min: 21, max: 30});
console.log('Recommendation model: term credit frame cap passed');

{
  const standing = 'Trạng thái mở lớp trong học kỳ chưa được xác minh từ dữ liệu hiện có.';
  const important = 'Phương án có 14 tín chỉ, ít hơn mức 19–24 tín chỉ bạn chọn. Lý do: giới hạn 5 môn.';
  assert.deepEqual(splitWarnings([standing, important]), {standing: [standing], important: [important]});
  assert.deepEqual(splitWarnings(undefined), {standing: [], important: []});
}
console.log('Recommendation model: request warnings are kept apart from standing notes passed');
