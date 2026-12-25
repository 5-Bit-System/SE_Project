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

// How the total still needed comes down to what is left to plan; `taking` are the credits being studied now.
const takingPart = (left, taking, lang) => say(lang, `trong đó ${taking} đang học kỳ này`,
  `${taking} of them being taken this term`);
export function breakdownSentence({left, taking}, lang) {
  if (!(taking > 0) || !(left > 0)) return '';
  return say(lang, `Còn ${left + taking} tín chỉ, ${takingPart(left, taking, lang)}, nên còn ${left} để xếp.`,
    `${creditWord(lang, left + taking)} left, ${takingPart(left, taking, lang)}, so ${left} to plan.`);
}
// True when one of the last two replies already gave that explanation, so it is not repeated at once.
export function breakdownSaid(messages, {left, taking}, lang) {
  if (!(taking > 0)) return false;
  const marker = takingPart(left, taking, lang);
  return (Array.isArray(messages) ? messages : []).filter(message => message?.who === 'bot').slice(-2)
    .some(message => (message.quiet || []).some(line => line.includes(marker)));
}

// Why next term cannot take more: the thesis waits for its own last term, or nothing else is left.
// `total`: the credits really listed; before there is a list the number is only near, as courses come whole.
export function placeableSentence({left, thesis, total, taking = 0}, lang) {
  const about = number => total ? String(total) : say(lang, `khoảng ${number}`, `about ${number}`);
  if (taking > 0 && left > 0) {
    const all = left + taking, part = takingPart(left, taking, lang);
    return thesis?.held
      ? say(lang, `Bạn còn ${all} tín chỉ, ${part}, nên còn ${left} để xếp; khóa luận ${thesis.credits} để riêng kỳ cuối, nên kỳ tới chỉ xếp ${about(thesis.rest)}.`,
        `You have ${creditWord(lang, all)} left, ${part}, which leaves ${left} to plan; the thesis (${thesis.credits}) is kept for your last term, so next term holds ${about(thesis.rest)}.`)
      : say(lang, `Bạn còn ${all} tín chỉ, ${part}, nên chỉ còn ${left} để xếp và kỳ tới chỉ xếp ${about(left)}.`,
        `You have ${creditWord(lang, all)} left, ${part}, so only ${left} remain to plan and next term holds ${about(left)}.`);
  }
  return thesis?.held
    ? say(lang, `Bạn còn ${left} tín chỉ, trong đó khóa luận ${thesis.credits} để riêng kỳ cuối, nên kỳ tới chỉ xếp ${about(thesis.rest)}.`,
      `You have ${creditWord(lang, left)} left, ${thesis.credits} of them the thesis kept for your last term, so next term holds ${about(thesis.rest)}.`)
    : say(lang, `Bạn chỉ còn ${left} tín chỉ, nên kỳ tới chỉ xếp ${about(left)}.`,
      `You only have ${creditWord(lang, left)} left, so next term holds ${about(left)}.`);
}

// `left`: credits still needed after the courses taken now.
export const finishesProgramme = (total, left) => total > 0 && Number.isFinite(left) && total >= left;
// The list already holds everything that may come before the thesis, and the student asked for more than that.
export const thesisHoldsBack = (total, credits, thesis) =>
  Boolean(thesis?.held) && total > 0 && total < credits && total >= thesis.rest && credits > thesis.rest;

// Why the list is below the chosen number. `required`: required courses neither listed nor being studied;
// surplus electives can fill the credits of a programme that still misses one of them, or the thesis.
export function shortReason({total, credits, left, thesis, open = true, required = 0}) {
  if (!(total > 0) || !(total < credits)) return '';
  if (thesisHoldsBack(total, credits, thesis)) return 'thesis';
  if (thesis && !open) return 'only_thesis';
  if (!thesis && !required && finishesProgramme(total, left)) return 'finished';
  return open ? 'uneven' : 'closed';
}

// Why nothing else opens, when the courses still missing wait for another one. `strict`: it cannot be registered before.
function waitingClause(rows, lang) {
  const en = lang === 'en';
  const and = items => items.join(en ? ' and ' : items.some(item => / và /i.test(item)) ? ' cùng ' : ' và ');
  if (rows.length > 2) {
    const others = rows.length - 2, named = `${rows[0].name}, ${rows[1].name}`;
    return say(lang, `${named} và ${others} môn khác còn phải chờ học xong môn khác trước`,
      `${named} and ${others} other ${others === 1 ? 'course' : 'courses'} still wait for other courses`);
  }
  const one = ({name, after, strict}, several) => strict
    ? say(lang, `${name} chỉ đăng ký được sau khi qua ${after}`, `${name} can only be taken after passing ${after}`)
    : say(lang, `${name} thường học sau ${after}`, `${name} usually ${several ? 'follow' : 'follows'} ${after}`);
  const [first, second] = rows;
  if (!second) return one(first);
  if (first.after === second.after && !first.strict === !second.strict) {
    return one({...first, name: and([first.name, second.name])}, true);
  }
  return say(lang, `${one(first)}, còn ${one(second)}`, `${one(first)}, and ${one(second)}`);
}

// `edited`: the student has just changed the list, so the total is their own doing and needs no reason.
// `left`, `thesis` (the unfinished thesis, unless listed) and `open` (another course could still be listed)
// tell the reasons for a short list apart. `waiting`: [{name, after, strict?}], the courses still missing that wait
// for another one, with display names in the language of the reply.
export function creditNote({total, credits, touched, edited = false, lang, left, thesis, open = true, required = 0,
  taking = 0, told = false, waiting}) {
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
  const reason = shortReason({total, credits, left, thesis, open, required});
  // Said a moment ago: the short sentence is enough.
  const studied = told ? 0 : taking;
  if (reason === 'finished') {
    if (left > 0 && studied > 0) {
      return say(lang, `Bạn còn ${left + studied} tín chỉ, ${takingPart(left, studied, lang)}, nên chỉ cần xếp thêm ${left} là đủ chương trình, kỳ tới không cần học tới ${credits}.`,
        `You have ${creditWord(lang, left + studied)} left, ${takingPart(left, studied, lang)}, so you only need to plan ${left} more to complete the programme, and next term does not have to reach ${credits}.`);
    }
    return left > 0
      ? say(lang, `Bạn chỉ còn ${left} tín chỉ nữa là đủ chương trình, nên kỳ tới không cần học tới ${credits}.`,
        `You only need ${creditWord(lang, left)} more to complete the programme, so next term does not have to reach ${credits}.`)
      : say(lang, `Tính cả các môn đang học, bạn đã đủ tín chỉ của chương trình, nên kỳ tới không cần học tới ${credits}.`,
        `With the courses you are taking now you have enough credits for the programme, so next term does not have to reach ${credits}.`);
  }
  if (reason === 'thesis') return placeableSentence({left, thesis, total, taking: studied}, lang);
  const waits = (Array.isArray(waiting) ? waiting : []).filter(row => row?.name && row?.after);
  // With courses still waiting, "the list already holds the other courses" would not be true.
  if (reason === 'only_thesis' && !waits.length) {
    return say(lang, `Các môn khác bạn còn thiếu đã nằm trong danh sách, còn khóa luận ${thesis.credits} tín chỉ để riêng kỳ cuối, nên kỳ tới chỉ xếp ${total}.`,
      `The list already holds the other courses you still need, and the thesis of ${creditWord(lang, thesis.credits)} is kept for your last term, so next term holds ${total}.`);
  }
  if (reason === 'closed' || reason === 'only_thesis') {
    if (waits.length) {
      const why = waitingClause(waits, lang);
      return say(lang, `Tổng là ${total} tín chỉ, thấp hơn ${gap} so với ${against}, vì ${why}.`,
        `The total is ${creditWord(lang, total)}, ${gap} below ${against}, because ${why}.`);
    }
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
