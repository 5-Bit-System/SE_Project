import assert from 'node:assert/strict';
import {breakdownSaid, breakdownSentence, placeableSentence, capCredits, creditFrameNote, creditNote, inviteFill, LIGHT_TERM_CREDITS, pickInvite, proposalMax} from '../../app/static/recommendation-chat-credits.mjs';

/* capCredits */
const payload = Object.freeze({credits: 18, credit_tolerance: 2, topics: ['a']});
assert.deepEqual(capCredits(payload), {credits: 18, credit_tolerance: 0, topics: ['a']});
assert.notEqual(capCredits(payload), payload);
assert.deepEqual(capCredits({credits: 16}), {credits: 16, credit_tolerance: 0});

/* creditNote */
const note = extra => creditNote({total: 16, credits: 18, touched: true, lang: 'vi', ...extra});
assert.equal(note(), 'Tổng là 16 tín chỉ, thấp hơn 2 so với mức bạn chọn, vì các môn còn chọn được cho kỳ tới không ghép được đúng 18.');
assert.equal(note({lang: 'en'}), 'The total is 16 credits, 2 below the number you chose, because the courses still open to you next term cannot add up to exactly 18.');
assert.equal(note({total: 20}), 'Tổng là 20 tín chỉ, cao hơn 2 so với mức bạn chọn, vì bạn đã thêm hoặc đổi môn.');
assert.equal(note({total: 20, lang: 'en'}), 'The total is 20 credits, 2 above the number you chose, because you added or changed courses.');
assert.equal(note({total: 14, credits: 16, touched: false}),
  'Tổng là 14 tín chỉ, thấp hơn 2 so với mức mặc định 16, vì các môn còn chọn được cho kỳ tới không ghép được đúng 16.');
assert.equal(note({total: 14, credits: 16, touched: false, lang: 'en'}),
  'The total is 14 credits, 2 below the default of 16, because the courses still open to you next term cannot add up to exactly 16.');
assert.equal(note({total: 19, credits: 16, touched: false}),
  'Tổng là 19 tín chỉ, cao hơn 3 so với mức mặc định 16, vì bạn đã thêm hoặc đổi môn.');
assert.equal(note({total: 19, credits: 16, touched: false, lang: 'en'}),
  'The total is 19 credits, 3 above the default of 16, because you added or changed courses.');
assert.match(note({total: 1, lang: 'en'}), /^The total is 1 credit, /);
for (const lang of ['vi', 'en']) {
  assert.equal(note({total: 18, lang}), '', 'equal');
  assert.equal(note({total: 0, lang}), '', 'empty list');
  assert.equal(note({total: 0, touched: false, lang}), '');
  for (const total of [15, 17, 19, 20]) assert.doesNotMatch(note({total, lang}), /Thuật toán|algorithm/);
}

/* inviteFill */
const fill = extra => inviteFill({total: 16, max: 30, light: false, ...extra});
assert.equal(fill(), 4);
assert.equal(fill({total: 27}), 3);
assert.equal(fill({total: 29}), 1);
assert.equal(fill({total: 30}), 0, 'at max');
assert.equal(fill({total: 32}), 0, 'over max');
assert.equal(fill({total: 0}), 0);
assert.equal(fill({light: true}), 0);
assert.equal(fill({max: undefined}), 0);

/* pickInvite */
const course = (code, extra = {}) => Object.freeze({code, credits: 3, requirement_type: 'required', ...extra});
const candidates = Object.freeze([null, undefined, 'x', 7, {}, course(''), course('BAD', {credits: '3'}),
  course('NONE', {credits: 0}), course('E', {requirement_type: 'elective'}),
  course('G', {requirement_type: 'graduation'}), course('X', {requirement_type: 'required_excluded'}),
  course('IN'), course('BIG', {credits: 5}), course('OK', {credits: 4}), course('LATER')]);
const listed = Object.freeze(['IN']);
assert.equal(pickInvite(candidates, {total: 16, max: 20, listed}).code, 'OK', 'exactly at max');
assert.equal(pickInvite(candidates, {total: 17, max: 20, listed}).code, 'LATER');
assert.equal(pickInvite(candidates, {total: 18, max: 20, listed}), null);
assert.equal(pickInvite(candidates, {total: 16, max: 30}).code, 'IN', 'no listed');
for (const odd of [null, undefined, {}, 'abc', []]) assert.equal(pickInvite(odd, {total: 1, max: 30, listed}), null);
/* creditFrameNote and proposalMax */
const range = {min: 10, max: 30, usualMin: 11, usualMax: 24};
assert.equal(creditFrameNote(25, range, 'vi'), 'Quy chế thường cho 11–24 tín chỉ một kỳ, bạn nhớ hỏi trường trước khi đăng ký.');
assert.match(creditFrameNote(10, range, 'en'), /11–24 credits/);
for (const credits of [11, 16, 24, undefined]) assert.equal(creditFrameNote(credits, range, 'vi'), '');
assert.equal(creditFrameNote(30, {min: 10, max: 30, usualMin: null, usualMax: null}, 'vi'), '');
assert.deepEqual([16, 24, 27].map(credits => proposalMax(range, credits)), [24, 24, 27]);
assert.equal(proposalMax({max: 30, usualMax: null}, 16), 30);
assert.equal(LIGHT_TERM_CREDITS, 14);

/* The reasons for a list below the chosen number. */
const short = extra => creditNote({total: 10, credits: 24, touched: true, lang: 'vi', left: 40, ...extra});
assert.equal(short({left: 10}), 'Bạn chỉ còn 10 tín chỉ nữa là đủ chương trình, nên kỳ tới không cần học tới 24.');
assert.match(short({left: 0}), /đã đủ tín chỉ của chương trình/);
assert.match(short({open: false}), /không còn môn nào khác mở được/);
// Surplus electives fill the credits, but a required course or the thesis is still missing: not finished.
assert.doesNotMatch(short({left: 10, required: 1}), /đủ chương trình/);
assert.equal(short({left: 13, total: 17, credits: 30, open: false, thesis: {held: false, rest: 6, credits: 7}}),
  'Các môn khác bạn còn thiếu đã nằm trong danh sách, còn khóa luận 7 tín chỉ để riêng kỳ cuối, nên kỳ tới chỉ xếp 17.');
assert.match(short(), /không ghép được đúng 24/);
const thesis = {held: true, rest: 15, credits: 7};
for (const credits of [24, 30]) {
  assert.equal(creditNote({total: 15, credits, touched: true, lang: 'vi', left: 22, thesis}),
    'Bạn còn 22 tín chỉ, trong đó khóa luận 7 để riêng kỳ cuối, nên kỳ tới chỉ xếp 15.');
}
// Courses come whole, so the list may end a little above what is needed: the sentence gives its real total.
assert.match(creditNote({total: 16, credits: 30, touched: true, lang: 'vi', left: 22, thesis}), /nên kỳ tới chỉ xếp 16\.$/);
assert.equal(creditNote({total: 15, credits: 15, touched: true, lang: 'vi', left: 22, thesis}), '');
assert.match(creditNote({total: 9, credits: 10, touched: true, lang: 'vi', left: 22, thesis}), /không ghép được đúng 10/);
console.log('recommendation chat credits: OK');

/* Courses being studied now: the sentences show how the total comes down to what is left to plan. */
{
  assert.equal(breakdownSentence({left: 7, taking: 15}, 'vi'), 'Còn 22 tín chỉ, trong đó 15 đang học kỳ này, nên còn 7 để xếp.');
  assert.equal(breakdownSentence({left: 1, taking: 1}, 'en'), '2 credits left, 1 of them being taken this term, so 1 to plan.');
  assert.equal(breakdownSentence({left: 7, taking: 0}, 'vi'), '');
  assert.equal(breakdownSentence({left: 0, taking: 15}, 'vi'), '');
  const done = extra => creditNote({total: 6, credits: 16, touched: true, left: 7, lang: 'vi', ...extra});
  assert.equal(creditNote({total: 7, credits: 16, touched: true, left: 7, taking: 15, lang: 'vi'}),
    'Bạn còn 22 tín chỉ, trong đó 15 đang học kỳ này, nên chỉ cần xếp thêm 7 là đủ chương trình, kỳ tới không cần học tới 16.');
  assert.equal(creditNote({total: 7, credits: 16, touched: true, left: 7, taking: 15, lang: 'en'}),
    'You have 22 credits left, 15 of them being taken this term, so you only need to plan 7 more to complete the programme, and next term does not have to reach 16.');
  // Nothing in progress, or explained a moment ago: the old sentence.
  const old = 'Bạn chỉ còn 7 tín chỉ nữa là đủ chương trình, nên kỳ tới không cần học tới 16.';
  assert.equal(done({total: 7, taking: 0}), old);
  assert.equal(done({total: 7, taking: 15, told: true}), old);
  const waiting = {held: true, rest: 2, credits: 5};
  assert.equal(placeableSentence({left: 7, taking: 15, thesis: waiting}, 'vi'),
    'Bạn còn 22 tín chỉ, trong đó 15 đang học kỳ này, nên còn 7 để xếp; khóa luận 5 để riêng kỳ cuối, nên kỳ tới chỉ xếp khoảng 2.');
  assert.equal(placeableSentence({left: 7, taking: 15}, 'en'),
    'You have 22 credits left, 15 of them being taken this term, so only 7 remain to plan and next term holds about 7.');
  const reply = {who: 'bot', quiet: [done({total: 7, taking: 15})]};
  assert.ok(breakdownSaid([reply, {who: 'user', text: 'x'}], {left: 7, taking: 15}, 'vi'));
  assert.ok(!breakdownSaid([reply, {who: 'bot'}, {who: 'bot'}], {left: 7, taking: 15}, 'vi'));
  assert.ok(!breakdownSaid(undefined, {left: 7, taking: 15}, 'vi'));
}
console.log('recommendation chat breakdown: OK');

/* Courses still missing that wait for another one. */
{
  const closed = extra => creditNote({total: 15, credits: 30, touched: true, lang: 'vi', left: 40, open: false, ...extra});
  const old = 'Tổng là 15 tín chỉ, thấp hơn 15 so với mức bạn chọn, vì tôi không còn môn nào khác mở được cho bạn trong kỳ tới.';
  for (const waiting of [undefined, null, [], [null], [{name: 'A'}]]) assert.equal(closed({waiting}), old);
  const a = {name: 'Phân tích và thiết kế hệ thống thông tin', after: 'Công nghệ phần mềm'};
  const b = {name: 'Học máy', after: 'Xác suất'};
  const start = 'Tổng là 15 tín chỉ, thấp hơn 15 so với mức bạn chọn, vì ';
  assert.equal(closed({waiting: [a]}), `${start}Phân tích và thiết kế hệ thống thông tin thường học sau Công nghệ phần mềm.`);
  assert.equal(closed({waiting: [a, b]}),
    `${start}Phân tích và thiết kế hệ thống thông tin thường học sau Công nghệ phần mềm, còn Học máy thường học sau Xác suất.`);
  assert.equal(closed({waiting: [b, {name: 'Khai phá dữ liệu', after: 'Xác suất'}]}),
    `${start}Học máy và Khai phá dữ liệu thường học sau Xác suất.`);
  assert.equal(closed({waiting: [a, b, b, b]}),
    `${start}Phân tích và thiết kế hệ thống thông tin, Học máy và 2 môn khác còn phải chờ học xong môn khác trước.`);
  assert.equal(closed({waiting: [{...b, strict: true}]}), `${start}Học máy chỉ đăng ký được sau khi qua Xác suất.`);
  assert.equal(closed({lang: 'en', waiting: [{name: 'Machine Learning', after: 'Probability'}]}),
    'The total is 15 credits, 15 below the number you chose, because Machine Learning usually follows Probability.');
  assert.match(closed({lang: 'en', waiting: [a, b, b]}), /and 1 other course still wait for other courses\.$/);
  const thesis = {held: false, rest: 6, credits: 7};
  assert.match(closed({thesis}), /khóa luận 7/);
  assert.equal(closed({thesis, waiting: [b]}), `${start}Học máy thường học sau Xác suất.`);
  // Only a closed list uses it.
  assert.equal(closed({open: true, waiting: [a]}), closed({open: true}));
}
console.log('recommendation chat waiting courses: OK');
