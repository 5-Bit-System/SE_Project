import assert from 'node:assert/strict';
import {laterCredits, readRoadmap, roadmapKey, roadmapMessage, roadmapPayload, roadmapView}
  from '../../app/static/recommendation-chat-roadmap.mjs';

const settings = {credits: 18, light: false};
assert.equal(laterCredits(settings), 18);
assert.equal(laterCredits({credits: 24, light: true}), 16);

const listPayload = {program_id: 'khdl', expected_revision: 'r1', language: 'vi', max_credits: 18,
  selected_track_id: 't1', selected_graduation_path_id: 'thesis', primary_variant: 'fast',
  variants: {fast: {progress: 1}}, pinned_course_codes: ['A'], excluded_course_codes: ['X'],
  improvement_course_codes: [], include_improvements: false, in_progress_course_codes: ['P', 'Q'], unknown: 1,
  form_input: {values: {interest_topics: ['statistics'], orientation: null, workload: null}, explicit_fields: []}};
const request = (extra = {}, more = {}) => roadmapPayload({...listPayload, ...extra},
  {list: [{code: 'A'}, {code: 'B'}], term: {year: 2026, semester: 2}, settings, ...more});
const body = request();
for (const gone of ['variants', 'primary_variant', 'pinned_course_codes', 'excluded_course_codes',
  'improvement_course_codes', 'include_improvements', 'unknown']) assert.ok(!(gone in body), gone);
assert.deepEqual(body.ranking_weights, {progress: 1});
assert.deepEqual([body.course_codes, body.academic_year_start, body.semester, body.later_credits],
  [['A', 'B'], 2026, 2, 18]);
assert.equal(body.form_input, listPayload.form_input);

const key = roadmapKey(body);
assert.equal(roadmapKey(request({expected_revision: 'r2', language: 'en', in_progress_course_codes: ['Q', 'P']},
  {list: [{code: 'B'}, {code: 'A'}]})), key);
for (const changed of [request({}, {list: [{code: 'A'}]}), request({max_credits: 20}),
  request({}, {settings: {credits: 18, light: true}}), request({variants: {fast: {progress: 2}}}),
  request({selected_track_id: 't2'}), request({selected_graduation_path_id: 'courses'}),
  request({in_progress_course_codes: []}),
  request({form_input: {values: {interest_topics: [], orientation: null}}}),
  request({form_input: {values: {interest_topics: ['statistics'], orientation: 'research'}}})]) {
  assert.notEqual(roadmapKey(changed), key);
}

const course = (code, extra = {}) => ({code, name: `Môn ${code}`, name_en: `Course ${code}`, credits: 3,
  requirement_type: 'required', ...extra});
const term = (year, semester, given = false) => ({year, semester, given, credits: 6, courses: [course('A'), course('B')]});
const raw = {context_revision: 'r1', status: 'complete', reason: '', terms: [term(2026, 2, true), term(2027, 1)],
  missing: {credits: 0, courses: [], groups: []}};
const data = readRoadmap(raw);
assert.equal(data.terms.length, 2);
for (const bad of [null, 'x', [], {}, {...raw, status: 'done'}, {...raw, terms: []}, {...raw, terms: [null]},
  {...raw, terms: Array(21).fill(term(2027, 1))}, {...raw, terms: [{...term(2027, 1), credits: 31}]},
  {...raw, terms: [{...term(2027, 1), semester: 9}]},
  {...raw, terms: [{...term(2027, 1), courses: Array(21).fill(course('A'))}]},
  {...raw, status: 'partial', reason: 'other'}]) assert.equal(readRoadmap(bad), null);
assert.equal(readRoadmap({...raw, terms: [{...term(2027, 1), courses: [course('A', {name: 'x'.repeat(999)})]}]})
  .terms[0].courses[0].name.length, 300);

const view = roadmapView({state: 'ready', data, lang: 'vi'});
assert.equal(view.lead, 'Dự kiến còn khoảng 2 kỳ, tính cả kỳ tới.');
assert.deepEqual([view.terms.length, view.terms[0].key, view.terms[0].label, view.terms[0].size],
  [1, '2027-1', 'Học kỳ 1, 2027–2028', '2 môn · 6 tín chỉ']);
assert.equal(view.missing, null);
assert.match(view.note, /qua hết các môn.*chưa biết kỳ nào/);
assert.equal(roadmapView({state: 'ready', data, lang: 'en'}).terms[0].rows[0].name, 'Course A');

const only = readRoadmap({...raw, terms: [term(2026, 2, true)]});
assert.equal(roadmapMessage({state: 'ready', data: only, lang: 'vi'}).text,
  'Học xong danh sách này là đủ chương trình, nếu qua hết các môn.');

const partial = readRoadmap({...raw, status: 'partial', reason: 'no_course_fits',
  missing: {credits: null, courses: 'ABCDEFGH'.split('').map(code => course(code)), groups: [{name: 'Nhóm', credits: 3}]}});
const short = roadmapView({state: 'ready', data: partial, lang: 'vi'});
assert.doesNotMatch(short.lead, /\d/);
assert.deepEqual(short.missing.items.slice(4), ['Môn E', 'và 3 môn khác', 'Nhóm: thiếu 3 tín chỉ']);
assert.match(short.missing.text, /Khoa/);
for (const reason of ['term_limit', 'time_limit', 'unknown_total', '']) {
  const next = roadmapView({state: 'ready', data: readRoadmap({...raw, status: 'partial', reason}), lang: 'en'});
  assert.ok(next.missing.text);
  assert.equal(next.retry, reason === 'time_limit');
}

for (const lang of ['vi', 'en']) {
  for (const state of ['loading', 'failed', 'none']) {
    const message = roadmapMessage({state, data: null, lang});
    assert.equal(message.who, 'bot');
    assert.ok(message.text.endsWith('.'));
  }
}
assert.equal(roadmapView({state: 'ready', data: null, lang: 'vi'}).state, 'failed');
console.log('recommendation chat roadmap: ok');
