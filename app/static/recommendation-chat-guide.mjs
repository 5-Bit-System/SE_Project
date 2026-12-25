/* Words and numbers around the question screen: steps, option hints, known facts, answers. No DOM, no network.
   Contract section F. Every function accepts missing or odd data and leaves out what it cannot tell. */

const pick = (lang, pair) => lang === 'en' ? pair[1] : pair[0];
const array = value => Array.isArray(value) ? value : [];

const STEP_NAMES = {
  studying: ['Đang học', 'Studying'],
  track: ['Định hướng', 'Track'],
  path: ['Tốt nghiệp', 'Graduation'],
  priority: ['Ưu tiên', 'Priority'],
  credits: ['Tín chỉ', 'Credits'],
  topics: ['Chủ đề', 'Topics'],
  orientation: ['Kiểu học', 'Study style'],
};

export function stepName(kind, lang) {
  return Object.hasOwn(STEP_NAMES, kind) ? pick(lang, STEP_NAMES[kind]) : '';
}

export function stepsView({order, step, answered, lang} = {}) {
  return array(order).filter(kind => stepName(kind, lang)).map(kind => {
    const state = kind === step ? 'now' : array(answered).includes(kind) ? 'done' : 'todo';
    return {kind, label: stepName(kind, lang), state, open: state === 'done'};
  });
}

// Must stay true to WEIGHTS in recommendation-model.mjs and to applyAnswer in recommendation-chat-model.mjs.
const PRIORITY_HINTS = {
  graduation: ['Tôi xếp các môn bắt buộc lên trước.', 'I put required courses first.'],
  direction: ['Môn hợp chủ đề bạn thích được xếp trước, môn bắt buộc có thể để sau.',
    'Courses that match your topics come first; required courses may come later.'],
  light: ['Tôi lấy tối đa 14 tín chỉ và cân bằng các yếu tố còn lại.',
    'I take at most 14 credits and balance everything else.'],
  balanced: ['Tôi cân nhắc cùng lúc môn bắt buộc, chủ đề và khối lượng học.',
    'I weigh required courses, topics and workload together.'],
};

// `remaining`: credits still needed to graduate, so each size of term can say how long the rest takes.
export function optionHint(kind, id, {lang, topicCounts, orientationCounts, remaining} = {}) {
  if (kind === 'priority') return Object.hasOwn(PRIORITY_HINTS, id) ? pick(lang, PRIORITY_HINTS[id]) : '';
  if (kind === 'credits') {
    const credits = Number(id);
    if (!Number.isFinite(credits) || credits < 3 || credits > 30) return '';
    if (!Number.isFinite(remaining) || remaining <= 0) return '';
    const terms = Math.ceil(remaining / credits);
    return pick(lang, [`Cần khoảng ${terms} kỳ để đủ tín chỉ`, `About ${terms} ${terms === 1 ? 'term' : 'terms'} to finish your credits`]);
  }
  const counts = kind === 'topics' ? topicCounts : kind === 'orientation' ? orientationCounts : null;
  const count = counts && Object.hasOwn(counts, id) ? counts[id] : 0;
  if (!Number.isInteger(count) || count <= 0) return '';
  return pick(lang, [`${count} môn học được kỳ tới`,
    `${count} ${count === 1 ? 'course' : 'courses'} you can take next term`]);
}

const OTHER_BRANCH = ['track_mismatch', 'graduation_path_mismatch'];

// Credits still to be planned: not earned, and not in a course being studied now. NaN when the board states no total.
export function creditsLeft(board, studying) {
  const total = board?.progress?.total, taking = new Set(array(studying));
  const rows = [...array(board?.courses?.eligible), ...array(board?.courses?.blocked)];
  const pending = rows.filter(row => taking.has(row?.code) && row.counted_in_total !== false)
    .reduce((sum, row) => sum + (Number.isFinite(row.credits) ? row.credits : 0), 0);
  return total?.required_credits - total?.earned_credits - pending;
}

// Required courses of this student not completed and not being studied; null when the board cannot tell.
function requiredLeft(board, studying) {
  const {eligible, blocked} = board?.courses || {};
  if (!Array.isArray(eligible) || !Array.isArray(blocked)) return null;
  // The server marks courses of another track or graduation path in the reasons of a blocked row.
  const rows = [...eligible, ...blocked].filter(row => row?.requirement_type === 'required'
    && row.counted_in_total !== false
    && !array(row.reasons).some(reason => OTHER_BRANCH.includes(reason?.kind)));
  // Without a chosen track or path nothing is marked, so a required row of one branch makes the count unsure.
  if (!board.progress?.selected_track_id) {
    const groups = new Set(array(board.selections?.tracks).flatMap(track => array(track?.choice_group_ids)));
    if (rows.some(row => array(row.groups).some(group => groups.has(group?.id)))) return null;
  }
  if (!board.progress?.selected_graduation_path_id) {
    const codes = new Set(array(board.selections?.paths).flatMap(path => array(path?.course_codes)));
    if (rows.some(row => codes.has(row.code))) return null;
  }
  return new Set(rows.map(row => row.code).filter(code => !array(studying).includes(code))).size;
}

export function knownFacts({board, credits, studying, lang} = {}) {
  const facts = [];
  const total = board?.progress?.total;
  const earned = total?.earned_credits, needed = total?.required_credits;
  const valid = Number.isFinite(earned) && Number.isFinite(needed) && earned >= 0 && needed > 0;
  if (valid && earned > 0) {
    facts.push({id: 'earned', label: pick(lang, ['Đã tích luỹ', 'Earned']),
      value: pick(lang, [`${earned}/${needed} tín chỉ`, `${earned}/${needed} credits`]),
      part: Math.min(1, Math.max(0, earned / needed))});
  }
  const left = requiredLeft(board, studying);
  if (left > 0) {
    facts.push({id: 'required', label: pick(lang, ['Môn bắt buộc còn thiếu', 'Required courses left']),
      value: pick(lang, [`${left} môn`, `${left} ${left === 1 ? 'course' : 'courses'}`])});
  }
  const each = Number(credits);
  const open = creditsLeft(board, studying);
  if (valid && open > 0 && Number.isFinite(each) && each > 0) {
    const terms = Math.ceil(open / each);
    facts.push({id: 'terms', label: pick(lang, ['Ước tính còn lại', 'Estimate of what is left']),
      value: pick(lang, [`Khoảng ${terms} kỳ nếu học ${each} tín chỉ mỗi kỳ`,
        `About ${terms} ${terms === 1 ? 'term' : 'terms'} at ${each} credits a term`])});
  }
  return facts;
}

export function answersView({answered, labelOf, lang} = {}) {
  return array(answered)
    .map(kind => ({kind, label: stepName(kind, lang), value: (typeof labelOf === 'function' && labelOf(kind)) || ''}))
    .filter(row => row.label && row.value);
}
