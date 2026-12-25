// Credits: the number the student picked is a maximum. Pure functions, no DOM, no network.

const INVITE_MAX = 4;
// A light term stays at this many credits even though the student may choose fewer.
export const LIGHT_TERM_CREDITS = 14;

const say = (lang, vi, en) => lang === 'en' ? en : vi;
const creditWord = (lang, n) => say(lang, `${n} tín chỉ`, `${n} ${n === 1 ? 'credit' : 'credits'}`);

export const capCredits = payload => ({...payload, credit_tolerance: 0});

// A short reminder when the chosen number is outside the usual frame of a main term; it never blocks.
export function creditFrameNote(credits, range, lang) {
  const {usualMin, usualMax} = range || {};
  if (!Number.isFinite(credits) || !Number.isFinite(usualMin) || !Number.isFinite(usualMax)
      || (credits >= usualMin && credits <= usualMax)) return '';
  return say(lang, `Quy chế thường cho ${usualMin}–${usualMax} tín chỉ một kỳ, bạn nhớ hỏi trường trước khi đăng ký.`,
    `The rules usually allow ${usualMin}–${usualMax} credits a term, so check with the university before you register.`);
}

// The most credits the page may propose on its own: the usual frame, unless the student already chose more.
export function proposalMax(range, credits) {
  const usual = Number.isFinite(range?.usualMax) ? range.usualMax : range?.max;
  return Math.min(range?.max, Math.max(usual, Number.isFinite(credits) ? credits : usual));
}

// Why next term cannot take more: the thesis waits for its own last term, or nothing else is left.
export function placeableSentence({left, thesis}, lang) {
  return thesis?.held
    ? say(lang, `Bạn còn ${left} tín chỉ, trong đó khóa luận ${thesis.credits} để riêng kỳ cuối, nên kỳ tới xếp nhiều nhất ${thesis.rest}.`,
      `You have ${creditWord(lang, left)} left, ${thesis.credits} of them the thesis kept for your last term, so next term holds at most ${thesis.rest}.`)
    : say(lang, `Bạn chỉ còn ${left} tín chỉ, nên kỳ tới xếp nhiều nhất ${left}.`,
      `You only have ${creditWord(lang, left)} left, so next term holds at most ${left}.`);
}

// `left`: credits still needed after the courses taken now.
export const finishesProgramme = (total, left) => total > 0 && Number.isFinite(left) && total >= left;
// The list already holds everything that may come before the thesis, and the student asked for more than that.
export const thesisHoldsBack = (total, credits, thesis) =>
  Boolean(thesis?.held) && total > 0 && total < credits && total >= thesis.rest && credits > thesis.rest;

// `edited`: the student has just changed the list, so the total is their own doing and needs no reason.
// `left`, `thesis` (the unfinished thesis, unless listed) and `open` (another course could still be listed)
// tell the reasons for a short list apart.
export function creditNote({total, credits, touched, edited = false, lang, left, thesis, open = true}) {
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
  if (total < credits && finishesProgramme(total, left)) {
    return left > 0
      ? say(lang, `Bạn chỉ còn ${left} tín chỉ nữa là đủ chương trình, nên kỳ tới không cần học tới ${credits}.`,
        `You only need ${creditWord(lang, left)} more to complete the programme, so next term does not have to reach ${credits}.`)
      : say(lang, `Tính cả các môn đang học, bạn đã đủ tín chỉ của chương trình, nên kỳ tới không cần học tới ${credits}.`,
        `With the courses you are taking now you have enough credits for the programme, so next term does not have to reach ${credits}.`);
  }
  if (thesisHoldsBack(total, credits, thesis)) return placeableSentence({left, thesis}, lang);
  if (total < credits && !open) {
    return say(lang,
      `Tổng là ${total} tín chỉ, thấp hơn ${gap} so với ${against}, vì tôi không còn môn nào khác mở được cho bạn trong kỳ tới.`,
      `The total is ${creditWord(lang, total)}, ${gap} below ${against}, because I have no other course open to you next term.`);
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
