import assert from 'node:assert/strict';
import {capCredits, creditNote, inviteFill, pickInvite, inviteText} from '../../app/static/recommendation-chat-credits.mjs';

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

/* inviteText */
assert.equal(inviteText('Xác suất thống kê', 4, {total: 16, lang: 'vi'}),
  'Nếu học được 20 tín chỉ, bạn nên thêm Xác suất thống kê (4 tín chỉ), là môn bắt buộc bạn chưa học.');
assert.equal(inviteText('Probability', 4, {total: 16, lang: 'en'}),
  'If you can take 20 credits, you should add Probability (4 credits), a required course you have not taken yet.');
assert.match(inviteText('P', 1, {total: 16, lang: 'en'}), /\(1 credit\)/);

console.log('recommendation chat credits: OK');
