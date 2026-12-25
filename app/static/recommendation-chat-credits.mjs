// Credits: the number the student picked is a maximum. Pure functions, no DOM, no network.

const INVITE_MAX = 4;

const say = (lang, vi, en) => lang === 'en' ? en : vi;
const creditWord = (lang, n) => say(lang, `${n} tín chỉ`, `${n} ${n === 1 ? 'credit' : 'credits'}`);

export const capCredits = payload => ({...payload, credit_tolerance: 0});

// `edited`: the student has just changed the list, so the total is their own doing and needs no reason.
export function creditNote({total, credits, touched, edited = false, lang}) {
  if (!total || !Number.isFinite(total) || !Number.isFinite(credits) || total === credits) return '';
  const gap = Math.abs(total - credits);
  // Without an answer the number is this page's default, not the student's choice.
  const against = touched ? say(lang, 'mức bạn chọn', 'the number you chose')
    : say(lang, `mức mặc định ${credits}`, `the default of ${credits}`);
  if (edited) {
    return total < credits
      ? say(lang, `Tổng là ${total} tín chỉ, thấp hơn ${gap} so với ${against}.`,
        `The total is ${creditWord(lang, total)}, ${gap} below ${against}.`)
      : say(lang, `Tổng là ${total} tín chỉ, cao hơn ${gap} so với ${against}.`,
        `The total is ${creditWord(lang, total)}, ${gap} above ${against}.`);
  }
  return total < credits
    ? say(lang,
      `Tổng là ${total} tín chỉ, thấp hơn ${gap} so với ${against}, vì các môn còn chọn được cho kỳ tới không ghép được đúng ${credits}.`,
      `The total is ${creditWord(lang, total)}, ${gap} below ${against}, because the courses still open to you next term cannot add up to exactly ${credits}.`)
    : say(lang,
      `Tổng là ${total} tín chỉ, cao hơn ${gap} so với ${against}, vì bạn đã thêm hoặc đổi môn.`,
      `The total is ${creditWord(lang, total)}, ${gap} above ${against}, because you added or changed courses.`);
}

// The most credits an invited extra course may have; 0 means do not invite.
export function inviteFill({total, max, light}) {
  if (light || !total) return 0;
  const room = Math.floor(max - total);
  return room > 0 ? Math.min(INVITE_MAX, room) : 0;
}

export function pickInvite(candidates, {total, max, listed}) {
  const taken = new Set(Array.isArray(listed) ? listed : []);
  return (Array.isArray(candidates) ? candidates : []).find(course =>
    course?.requirement_type === 'required'
    && typeof course.code === 'string' && course.code !== '' && !taken.has(course.code)
    && Number.isInteger(course.credits) && course.credits > 0 && total + course.credits <= max) || null;
}

export function inviteText(name, credits, {total, lang}) {
  const sum = total + credits;
  return say(lang,
    `Nếu học được ${sum} tín chỉ, bạn nên thêm ${name} (${credits} tín chỉ), là môn bắt buộc bạn chưa học.`,
    `If you can take ${creditWord(lang, sum)}, you should add ${name} (${creditWord(lang, credits)}), a required course you have not taken yet.`);
}
