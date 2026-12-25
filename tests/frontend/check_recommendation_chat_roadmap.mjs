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

// Thesis flags and the highest choosable number of credits.
assert.ok(!('max_term_credits' in body) && !('required_first' in body) && !('solo_thesis' in body));
for (const max of [null, undefined, '23', 2.5]) assert.ok(!('max_term_credits' in request({}, {max})));
const flagged = request({required_first: true, solo_thesis: 'keep_terms'}, {max: 23});
assert.deepEqual([flagged.required_first, flagged.solo_thesis, flagged.max_term_credits], [true, 'keep_terms', 23]);
for (const changed of [request({required_first: true}), request({solo_thesis: 'keep_terms'}),
  request({solo_thesis: 'add_term'}), request({}, {max: 23})]) assert.notEqual(roadmapKey(changed), key);
assert.notEqual(roadmapKey(request({solo_thesis: 'keep_terms'})), roadmapKey(request({solo_thesis: 'add_term'})));
assert.equal(request({}, {settings: {credits: 24, light: true}, max: 23}).later_credits, 16);

const thesis = (extra = {}) => ({companions: 3, suggested_credits: 20, reason: 'keep_terms', ...extra});
assert.equal(data.thesis, null);
assert.equal(readRoadmap({...raw, thesis: null}).thesis, null);
assert.deepEqual(readRoadmap({...raw, thesis: thesis()}).thesis, thesis());
for (const bad of ['x', [], {}, thesis({companions: -1}), thesis({companions: 21}), thesis({companions: '2'}),
  thesis({suggested_credits: 0}), thesis({suggested_credits: 31}), thesis({suggested_credits: undefined}),
  thesis({reason: 'other'}), thesis({reason: null})]) assert.equal(readRoadmap({...raw, thesis: bad}), null);

const about = (extra, lang) => roadmapView({state: 'ready', data: readRoadmap({...raw, thesis: thesis(extra)}), lang});
for (const lang of ['vi', 'en']) {
  assert.equal(view.thesis, null);
  for (const companions of [0, 1]) assert.equal(about({companions, reason: '', suggested_credits: null}, lang).thesis, null);
  for (const state of ['loading', 'failed', 'none']) assert.equal(roadmapView({state, data: null, lang}).thesis, null);
}
const why = 'Kỳ làm khóa luận còn phải học thêm vài môn, vì tách ra thì bạn ra trường muộn hơn một kỳ.';
assert.deepEqual(about({}, 'vi').thesis, {text: `${why} Nếu học được 20 tín chỉ mỗi kỳ, kỳ đó chỉ còn nhiều nhất một môn đi cùng.`,
  suggest: {credits: 20, label: 'Đổi sang 20 tín chỉ mỗi kỳ'}});
assert.deepEqual(about({suggested_credits: null}, 'vi').thesis, {text: why, suggest: null});
assert.deepEqual(about({reason: 'small_term', suggested_credits: null}, 'vi').thesis,
  {text: 'Vài môn còn lại quá ít để mở riêng một kỳ, nên tôi xếp cùng khóa luận.', suggest: null});
assert.match(about({}, 'en').thesis.text, /one term later\. If you can take 20 credits a term/);
assert.deepEqual(about({}, 'en').thesis.suggest, {credits: 20, label: 'Switch to 20 credits a term'});
assert.equal(about({suggested_credits: 1}, 'en').thesis.suggest.label, 'Switch to 1 credit a term');
assert.doesNotMatch(about({suggested_credits: null}, 'en').thesis.text, /\d/);
assert.equal(about({reason: 'small_term', suggested_credits: null}, 'en').thesis.suggest, null);
for (const lang of ['vi', 'en']) {
  const message = roadmapMessage({state: 'ready', data: readRoadmap({...raw, thesis: thesis()}), lang});
  assert.deepEqual(message.quiet, [about({}, lang).note, about({}, lang).thesis.text]);
  assert.equal(roadmapMessage({state: 'ready', data, lang}).quiet.length, 1);
}
// The wide credit range reaches the roadmap and tells its answers apart.
assert.equal(request({wide_credit_range: true}).wide_credit_range, true);
assert.notEqual(roadmapKey(request({wide_credit_range: true})), key);
console.log('recommendation chat roadmap: ok');
