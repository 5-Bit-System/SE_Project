import assert from 'node:assert/strict';
import {reasonText, inviteSentence} from '../../app/static/recommendation-chat-reasons.mjs';

const NAMES = {
  PAR1: ['Tính toán song song', 'Parallel Computing'],
  LIN1: ['Môi trường lập trình Linux', 'Linux Programming Environment'],
  INT1: ['Thực tập thực tế về Khoa học dữ liệu', 'Data Science Internship'],
  DIS1: ['Toán rời rạc', 'Discrete Mathematics'],
  STA1: ['Thống kê ứng dụng', 'Applied Statistics'],
  DBS1: ['Cơ sở dữ liệu', 'Databases'],
  NLP1: ['Xử lí ngôn ngữ tự nhiên và học sâu', 'Natural Language Processing and Deep Learning'],
  AUT1: ['Tự động hóa', 'Automation'],
  IRE1: ['Tìm kiếm thông tin', 'Information Retrieval'],
  VIS1: ['Trực quan hóa dữ liệu', 'Data Visualisation'],
  BIG1: ['Quản trị dữ liệu lớn', 'Big Data Management'],
  THE1: ['Khóa luận tốt nghiệp', 'Graduation Thesis'],
};
const TOPICS = {ai: ['Trí tuệ nhân tạo', 'Artificial intelligence'], data: ['Dữ liệu', 'Data']};
const GROUPS = {app: ['Ứng dụng Khoa học dữ liệu', 'Data Science applications'], sys: ['Nhóm Hệ thống', 'Systems group']};
const WAYS = {theory: ['Lý thuyết', 'Theory'], practice: ['Thực hành', 'Practice'], research: ['Nghiên cứu', 'Research']};
const wordsFor = lang => {
  const get = table => id => table[id]?.[lang === 'en' ? 1 : 0] ?? id;
  return {course: get(NAMES), topic: get(TOPICS), group: get(GROUPS), orientation: get(WAYS), strict: id => id === 'INT1'};
};

const course = (code, kind, extra = {}) => ({code, kind, group: '', topics: [], orientation: false, needs: [], opens: [], ...extra});
const req = (code, extra) => course(code, 'required', extra);
const ele = (code, extra) => course(code, 'elective', extra);
const facts = extra => ({event: 'first', priority: '', topics: [], orientation: '', courses: [], added: [], removed: [],
  later: [], thesis: '', ...extra});

const practical = {orientation: true};
const sample = facts({priority: 'graduation', topics: ['ai'], orientation: 'practice', thesis: 'later', courses: [
  req('PAR1', practical), req('LIN1', practical), req('INT1', {orientation: true, needs: ['BIG1']}),
  ele('NLP1', {topics: ['ai']}), ele('AUT1', {topics: ['ai']}), ele('IRE1', {group: 'app'})]});
const six = ['PAR1', 'LIN1', 'INT1', 'DIS1', 'STA1', 'DBS1'].map(code => req(code));

const CASES = {
  sample,
  noAnswers: facts({courses: [req('DIS1'), req('DBS1'), ele('VIS1')]}),
  noAnswersOne: facts({courses: [req('DIS1')]}),
  graduationSix: facts({priority: 'graduation', courses: six}),
  graduationOneOpens: facts({priority: 'graduation', courses: [req('DIS1', {opens: ['STA1', 'DBS1', 'PAR1']})]}),
  directionTwo: facts({priority: 'direction', topics: ['ai', 'data'], orientation: 'research', courses: [
    req('STA1'), req('DBS1'), ele('NLP1', {topics: ['ai']}), ele('VIS1', {topics: ['data']}), ele('IRE1', {group: 'sys'})]}),
  directionElectives: facts({priority: 'direction', topics: ['ai'], orientation: 'theory', courses: [
    ele('NLP1', {topics: ['ai']}), ele('AUT1', {orientation: true})]}),
  lightOne: facts({priority: 'light', courses: [req('LIN1'), ele('VIS1', {group: 'app'})]}),
  balancedThree: facts({priority: 'balanced', topics: ['data'], courses: [
    req('STA1', {topics: ['data']}), req('DBS1', {topics: ['data']}), req('BIG1', {topics: ['data']})]}),
  zeroRequiredGroup: facts({priority: 'graduation', courses: [ele('IRE1', {group: 'app'}), ele('VIS1', {group: 'app'})]}),
  electivesNeither: facts({priority: 'balanced', courses: [ele('VIS1'), ele('AUT1')]}),
  requiredThenNeither: facts({courses: [req('DIS1'), ele('NLP1'), ele('AUT1'), ele('IRE1'), ele('VIS1')]}),
  retake: facts({priority: 'graduation', courses: [course('DIS1', 'retake'), req('STA1')]}),
  retakeOnly: facts({courses: [course('DIS1', 'retake'), course('STA1', 'retake'), course('DBS1', 'improvement')]}),
  needsMany: facts({courses: [req('PAR1', {needs: ['BIG1']}), req('LIN1', {needs: ['DIS1']}),
    ele('NLP1', {needs: ['STA1']}), ele('AUT1', {needs: ['BIG1']})]}),
  thesisNow: facts({priority: 'graduation', thesis: 'now', courses: [course('THE1', 'graduation'), req('LIN1')]}),
  otherKind: facts({courses: [course('VIS1', 'other')]}),
  recomputedBoth: facts({event: 'recomputed', priority: 'direction', topics: ['ai'], added: ['NLP1'], removed: ['STA1'],
    later: ['STA1'], courses: [ele('NLP1', {topics: ['ai']})]}),
  recomputedLight: facts({event: 'recomputed', priority: 'light', removed: ['VIS1', 'AUT1']}),
  recomputedAdded: facts({event: 'recomputed', added: ['DIS1', 'DBS1'], courses: [req('DIS1'), req('DBS1')]}),
  recomputedSame: facts({event: 'recomputed'}),
  swapped: facts({event: 'swapped', topics: ['data'], added: ['VIS1'], removed: ['AUT1'], courses: [ele('VIS1', {topics: ['data']})]}),
  dropped: facts({event: 'dropped', removed: ['DIS1'], later: ['DIS1']}),
  droppedTwo: facts({event: 'dropped', removed: ['DIS1', 'STA1'], later: ['DIS1', 'STA1'], added: ['IRE1'],
    courses: [ele('IRE1', {group: 'app'})]}),
  droppedElective: facts({event: 'dropped', removed: ['VIS1']}),
  added: facts({event: 'added', added: ['PAR1'], courses: [req('PAR1', {needs: ['BIG1']})]}),
  addedSwapOut: facts({event: 'added', added: ['NLP1'], removed: ['VIS1'], topics: ['ai'], courses: [ele('NLP1', {topics: ['ai']})]}),
};

const CODES = new RegExp(`\\b(${Object.keys(NAMES).join('|')})\\b`);
function clean(text, label) {
  for (const bad of [/undefined|null|NaN|\[object/, / {2}/, /\.\.|,,| [,.:]|:\./, CODES, /Đang tính theo|[()[\]]/]) {
    assert.doesNotMatch(text, bad, `${label}: ${text}`);
  }
  for (const paragraph of text.split('\n\n')) {
    assert.ok(paragraph.endsWith('.'), `${label}: ${paragraph}`);
    for (const sentence of paragraph.split(/(?<=\.) /)) {
      assert.equal(sentence[0], sentence[0].toUpperCase(), `${label}: ${sentence}`);
      for (const word of [/đúng/gi, /tự chọn/gi]) assert.ok((sentence.match(word) || []).length < 2, `${label}: ${sentence}`);
    }
  }
}

for (const [label, value] of Object.entries(CASES)) {
  for (const lang of ['vi', 'en']) {
    const text = reasonText(value, wordsFor(lang), lang);
    assert.ok(text, label);
    clean(text, `${label} ${lang}`);
    assert.doesNotMatch(text, /\d/, label);
    assert.ok(text.split('\n\n').length <= (value.event === 'first' ? 3 : 2), label);
    // Up to three required courses, and every changed course, are named.
    const required = value.courses.filter(c => c.kind === 'required').slice(0, 3).map(c => c.code);
    for (const code of value.event === 'first' ? required : [...value.added, ...value.removed, ...value.later]) {
      assert.ok(text.includes(NAMES[code][lang === 'en' ? 1 : 0]), `${label} ${lang} lacks ${code}: ${text}`);
    }
  }
}

const vi = key => reasonText(CASES[key], wordsFor('vi'), 'vi');
const en = key => reasonText(CASES[key], wordsFor('en'), 'en');
assert.match(vi('sample'), /ra trường đúng hạn.*Cả ba đều thiên về thực hành/s);
assert.match(vi('sample'), /bạn cần qua Quản trị dữ liệu lớn trong kỳ này thì mới đăng ký được/);
assert.match(en('sample'), /you can only register for Data Science Internship once you have passed/);
// An ordinary course only usually follows another one.
assert.match(vi('added'), /Riêng Tính toán song song thường học sau Quản trị dữ liệu lớn, môn bạn đang học kỳ này/);
assert.match(en('added'), /Parallel Computing usually follows Big Data Management/);
for (const key of ['added', 'needsMany']) {
  assert.doesNotMatch(vi(key), /mới đăng ký|cần qua/);
  assert.doesNotMatch(en(key), /only register|once you have passed/);
}
assert.match(vi('sample'), /Khóa luận tôi để dành cho kỳ cuối\./);
assert.match(vi('graduationSix'), /và vài môn nữa/);
assert.doesNotMatch(vi('graduationSix'), /Thống kê ứng dụng|Cơ sở dữ liệu/);
assert.doesNotMatch(vi('noAnswers'), /Bạn muốn|Bạn ưu tiên|thích|quan tâm/);
assert.doesNotMatch(vi('thesisNow'), /để dành/);
assert.doesNotMatch(vi('zeroRequiredGroup'), /bắt buộc|nhóm nhóm/);
assert.match(vi('dropped'), /vẫn phải học/);
assert.match(vi('recomputedSame'), /giữ nguyên/);
assert.match(en('dropped'), /it is a required course.*take it in/);
assert.match(en('droppedTwo'), /are required courses.*take them in/);
assert.match(en('sample'), /All three lean towards practice/);
assert.match(en('graduationOneOpens'), /opens the way to Applied Statistics and Databases/);

// Only some of the named courses share the style, so it is not claimed for them.
assert.doesNotMatch(reasonText(facts({orientation: 'practice', courses: [req('PAR1', practical), req('LIN1')]}),
  wordsFor('vi'), 'vi'), /thực hành/);
assert.equal(reasonText(facts({}), wordsFor('vi'), 'vi'), '');
assert.equal(reasonText(facts({courses: [req('UNKNOWN')]}), wordsFor('vi'), 'vi'), '');
for (const odd of [undefined, null, {}, {courses: [null], event: 'x'}]) assert.equal(reasonText(odd, wordsFor('vi'), 'vi'), '');

const INVITES = [
  {course: 'DIS1', priority: 'graduation', credits: 4, total: 22},
  {course: 'DIS1', priority: 'direction', topics: ['ai'], credits: 3, total: 19},
  {course: 'DIS1', priority: 'balanced', orientation: 'theory', credits: 1, total: 17},
  {course: {code: 'DIS1'}, priority: '', opens: ['STA1', 'DBS1', 'PAR1'], credits: 4, total: 20},
  {course: 'DIS1'},
];
for (const value of INVITES) {
  for (const lang of ['vi', 'en']) {
    const text = inviteSentence(value, wordsFor(lang), lang);
    clean(text.replace(/ \(\d+ [^)]+\)/, ''), 'invite');
    assert.equal(text.split(/(?<=\.) /).length, 2, text);
    if (value.total) assert.ok(text.includes(String(value.total)) && text.includes(`(${value.credits} `), text);
  }
}
assert.equal(inviteSentence({course: 'UNKNOWN'}, wordsFor('vi'), 'vi'), '');
assert.equal(inviteSentence(undefined, wordsFor('vi'), 'vi'), '');

for (const [key, lang] of [['sample', 'vi'], ['graduationSix', 'vi'], ['directionTwo', 'vi'], ['noAnswers', 'vi'],
  ['droppedTwo', 'vi'], ['recomputedBoth', 'vi'], ['sample', 'en'], ['needsMany', 'en']]) {
  console.log(`--- ${key} ${lang}\n${reasonText(CASES[key], wordsFor(lang), lang)}\n`);
}
console.log(inviteSentence(INVITES[0], wordsFor('vi'), 'vi'));
console.log(`OK: ${Object.keys(CASES).length * 2} texts, ${INVITES.length * 2} invitations`);
