const assert = require('node:assert/strict');
const test = require('node:test');
const { idOf, formatDate, badgeText, sourceUrl, unreadCount } = require('../../app/static/announcements.js');

test('announcement ids are normalized to strings', () => {
  assert.equal(idOf({ id: 'a1' }), 'a1');
  assert.equal(idOf({ id: 7 }), '7');
  assert.equal(idOf({}), '');
  assert.equal(idOf(null), '');
});

test('dates render in the requested locale and invalid values stay empty', () => {
  assert.equal(formatDate('2026-11-10T08:00:00Z', 'vi-VN'), '10/11/2026');
  assert.equal(formatDate('2026-11-10T08:00:00Z', 'en-GB'), '10/11/2026');
  assert.equal(formatDate(''), '');
  assert.equal(formatDate('not-a-date'), '');
  assert.equal(formatDate(null), '');
});

test('badge caps at 9+ and hides zero', () => {
  assert.equal(badgeText(0), '0');
  assert.equal(badgeText(3), '3');
  assert.equal(badgeText(9), '9');
  assert.equal(badgeText(10), '9+');
});

test('unread count ignores read ids and malformed items', () => {
  const items = [{ id: 'a' }, { id: 'b' }, { id: 'c' }, {}, null];
  assert.equal(unreadCount(items, []), 3);
  assert.equal(unreadCount(items, ['a']), 2);
  assert.equal(unreadCount(items, ['a', 'b', 'c']), 0);
  assert.equal(unreadCount([], ['a']), 0);
});

test('only web links are offered as a source', () => {
  assert.equal(sourceUrl('https://hus.vnu.edu.vn/tin'), 'https://hus.vnu.edu.vn/tin');
  assert.equal(sourceUrl('javascript:alert(1)'), '');
  assert.equal(sourceUrl(null), '');
});
