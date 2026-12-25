import assert from 'node:assert/strict';
import {choicesView} from '../../app/static/recommendation-chat-choices.mjs';

const rows = [
  {kind: 'studying', label: 'Đang học', value: 'Giải tích số, Tối ưu hóa', chosen: true, short: 'đang học 2 môn'},
  {kind: 'priority', label: 'Ưu tiên', value: 'Ra trường đúng hạn', chosen: true},
  {kind: 'credits', label: 'Tín chỉ', value: '18 tín chỉ', chosen: false},
  {kind: 'topics', label: 'Chủ đề', value: '', chosen: false},
];
const view = choicesView({rows, lang: 'vi'});
assert.equal(view.title, 'Bạn đã chọn');
assert.equal(view.brief, 'đang học 2 môn · Ra trường đúng hạn');
assert.deepEqual(view.toggle, {closed: 'Thay đổi', open: 'Thu gọn'});
assert.deepEqual(view.rows.map(row => row.kind), ['studying', 'priority', 'credits', 'topics']);
assert.deepEqual(view.rows[1], {kind: 'priority', label: 'Ưu tiên', value: 'Ra trường đúng hạn', muted: false,
  action: 'Sửa', actionLabel: 'Sửa: Ưu tiên'});
// A default the student did not pick is shown, but muted and offered as a choice.
assert.deepEqual(view.rows[2], {kind: 'credits', label: 'Tín chỉ', value: '18 tín chỉ', muted: true,
  action: 'Chọn', actionLabel: 'Chọn: Tín chỉ'});
assert.equal(view.rows[3].value, 'Chưa chọn');

assert.equal(choicesView({rows: rows.slice(2), lang: 'vi'}).brief, 'Bạn chưa chọn gì, tôi đang dùng mức mặc định.');
assert.equal(choicesView().brief, 'Bạn chưa chọn gì, tôi đang dùng mức mặc định.');
const english = choicesView({rows: [{kind: 'topics', label: 'Topics', value: '', chosen: false}], lang: 'en'});
assert.equal(english.title, 'Your choices');
assert.equal(english.brief, 'You have not chosen anything, so I am using the defaults.');
assert.deepEqual(english.toggle, {closed: 'Change', open: 'Close'});
assert.deepEqual([english.rows[0].value, english.rows[0].actionLabel], ['Not chosen', 'Choose: Topics']);

console.log('choices: ok');

// The graduation option in use is shown and marked even when the student never chose it.
{
  const rows = [{kind: 'path', label: 'Tốt nghiệp', chosen: false, value: 'Học phần thay thế', short: ''}];
  const shown = choicesView({rows, lang: 'vi'});
  assert.equal(shown.rows[0].value, 'Học phần thay thế (mặc định)');
  assert.match(shown.brief, /Học phần thay thế \(mặc định\)$/);
  assert.equal(choicesView({rows: [{...rows[0], chosen: true}], lang: 'vi'}).brief, 'Học phần thay thế');
}
