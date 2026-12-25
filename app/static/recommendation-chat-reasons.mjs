/* The bot's prepared explanation, used when the AI writer is not available. No DOM, no network.
   It says why, never how many courses or credits, and never a course code; a name it cannot look up is left out.
   Only inviteSentence states credits. */

const array = value => Array.isArray(value) ? value : [];
const codeOf = value => typeof value === 'string' ? value : value?.code || '';

// "Học máy" -> "học máy", but "AI" stays.
const lower = text => text.length > 1 && text[1] !== text[1].toLowerCase()
  ? text : text.charAt(0).toLowerCase() + text.slice(1);
const capital = text => text.charAt(0).toUpperCase() + text.slice(1);
const tidy = value => typeof value === 'string' ? value.replace(/\s+/g, ' ').trim().replace(/[.\s]+$/, '') : '';

function lookup(words, kind, id) {
  const value = tidy(id ? words?.[kind]?.(id) : '');
  return value === id && kind === 'course' ? '' : value;
}

// Course names that contain "and" themselves are joined with another word so the list stays readable.
function join(items, en) {
  if (items.length < 2) return items[0] || '';
  const head = items.slice(0, -1).join(', '), last = items.at(-1);
  if (!en) return `${head} ${items.some(item => / và /i.test(item)) ? 'cùng' : 'và'} ${last}`;
  if (items.length > 2) return `${head}, and ${last}`;
  return items.some(item => / and /i.test(item)) ? `${head}, as well as ${last}` : `${head} and ${last}`;
}

function nameList(names, en) {
  if (names.length <= 3) return join(names, en);
  return en ? `${names.slice(0, 3).join(', ')}, and a few others` : `${names.slice(0, 3).join(', ')} và vài môn nữa`;
}

const many = (names, one, more) => names.length > 1 ? more : one;

function context(facts, words, lang) {
  const en = lang === 'en';
  return {
    en, words,
    priority: facts?.priority || '',
    topics: array(facts?.topics),
    orientation: facts?.orientation || '',
    name: code => lookup(words, 'course', codeOf(code)),
    names: codes => [...new Set(array(codes).map(code => lookup(words, 'course', codeOf(code))).filter(Boolean))],
  };
}

const inSentence = (text, en) => en && /\s\p{Lu}/u.test(text) ? text : lower(text);
const way = ctx => lower(lookup(ctx.words, 'orientation', ctx.orientation));

/* The one reason a course is on the list, so courses that share it are told together. */
function reasonOf(course, ctx) {
  if (course.kind === 'retake' || course.kind === 'improvement' || course.kind === 'graduation') return {type: course.kind};
  if (course.kind === 'required') return {type: 'required'};
  const topic = array(course.topics).find(id => ctx.topics.includes(id) && lookup(ctx.words, 'topic', id));
  if (topic) return {type: 'topic', value: lower(lookup(ctx.words, 'topic', topic))};
  const group = course.group && lookup(ctx.words, 'group', course.group)
    .replace(/^(nhóm|group)\s+/i, '').replace(/\s+group$/i, '');
  if (group) return {type: 'group', value: inSentence(group, ctx.en)};
  if (course.orientation === true && way(ctx)) return {type: 'way', value: way(ctx)};
  return {type: 'other'};
}

function grouped(courses, ctx) {
  const groups = new Map();
  for (const course of courses) {
    const name = ctx.name(course);
    if (!name) continue;
    const reason = reasonOf(course, ctx), key = `${reason.type}|${reason.value || ''}`;
    if (!groups.has(key)) groups.set(key, {...reason, names: []});
    groups.get(key).names.push(name);
  }
  const order = ['retake', 'required', 'graduation', 'topic', 'group', 'way', 'improvement', 'other'];
  return [...groups.values()].sort((a, b) => order.indexOf(a.type) - order.indexOf(b.type));
}

// `again`: a topic was already mentioned, so the second one is worded differently.
function clause({type, value, names, subject}, ctx, again) {
  const list = subject || nameList(names, ctx.en);
  if (ctx.en) {
    const is = many(names, 'is', 'are');
    return {
      retake: `${list} ${is} worth retaking now, so you get ${many(names, 'it', 'them')} out of the way`,
      required: `${list} ${many(names, 'is a required course', 'are required courses')} you still need`,
      graduation: `${list} ${is} part of your graduation requirements`,
      topic: again ? `${list} ${many(names, 'goes', 'go')} with your interest in ${value}`
        : `${list} ${many(names, 'matches', 'match')} your interest in ${value}`,
      group: `${list} ${many(names, 'helps', 'help')} fill the ${value} group, where you are still short`,
      way: `${list} ${many(names, 'leans', 'lean')} towards ${value}, the way you like to study`,
      improvement: `${list} ${is} there so you can retake ${many(names, 'it', 'them')} and do better`,
      other: `I have also put ${list} on the list`,
    }[type];
  }
  return {
    retake: `bạn cần học lại ${list}, nên tôi xếp vào kỳ này để gỡ sớm`,
    required: `${list} ${many(names, 'là', 'đều là')} môn bắt buộc bạn còn thiếu`,
    graduation: `${list} thuộc phần tốt nghiệp của bạn`,
    topic: again ? `${list} thì hợp với mảng ${value} bạn thích` : `${list} đúng mảng ${value} bạn quan tâm`,
    group: `${list} bù cho nhóm ${value} bạn đang thiếu`,
    way: `${list} thiên về ${value}, hợp kiểu học bạn thích`,
    improvement: `tôi để thêm ${list} cho bạn học cải thiện`,
    other: `tôi cũng đưa ${list} vào danh sách`,
  }[type];
}

// Two reasons to a sentence, the second introduced by "còn".
function sentences(groups, ctx) {
  let topics = 0;
  const parts = groups.map(group => clause(group, ctx, group.type === 'topic' && topics++ > 0));
  const out = [];
  for (let i = 0; i < parts.length; i += 2) {
    const link = ctx.en ? ', and ' : ', còn ';
    out.push(`${capital(parts.slice(i, i + 2).join(link))}.`);
  }
  return out;
}

function requiredPart(courses, ctx) {
  const rows = courses.filter(course => ctx.name(course));
  const names = [...new Set(rows.map(course => ctx.name(course)))];
  if (!names.length) return '';
  const list = nameList(names, ctx.en), one = names.length === 1;
  const after = names.length <= 3 ? `: ${list}` : `, ${ctx.en ? 'such as' : 'như'} ${list}`;
  const lead = ctx.en ? {
    graduation: `You want to graduate on time, so I put the required ${one ? 'course' : 'courses'} you still need first${after}.`,
    direction: `You care most about your own direction, but required courses have to be taken sooner or later, so I kept ${list}.`,
    light: `You would like an easier term, and among the required courses I kept ${list}.`,
    balanced: `You want a balance, so I made sure required courses are not left behind${after}.`,
    '': `First, the required ${one ? 'course' : 'courses'} you still need${after}.`,
  } : {
    graduation: one ? `Bạn muốn ra trường đúng hạn nên tôi xếp ${list} lên trước, vì đây là môn bắt buộc bạn còn thiếu.`
      : `Bạn muốn ra trường đúng hạn nên tôi xếp môn bắt buộc còn thiếu lên trước${after}.`,
    direction: `Bạn ưu tiên hướng mình thích, nhưng môn bắt buộc thì sớm muộn cũng phải học nên tôi vẫn giữ ${list}.`,
    light: `Bạn muốn kỳ này nhẹ nhàng hơn, còn về môn bắt buộc thì tôi giữ ${list}.`,
    balanced: `Bạn muốn mọi thứ cân bằng nên tôi không để môn bắt buộc bị bỏ lại${after}.`,
    '': `Trước hết là môn bắt buộc bạn còn thiếu${after}.`,
  };
  const text = lead[ctx.priority] || lead[''];
  return [text, trait(rows.slice(0, 3), names.length, ctx) || opening(rows, ctx)].filter(Boolean).join(' ');
}

/* Something true of every course just named. */
function trait(named, total, ctx) {
  if (!named.length) return '';
  const size = named.length, more = total > size;
  const who = ctx.en
    ? (more ? 'Those I named' : size === 1 ? 'It' : size === 2 ? 'Both' : 'All three')
    : (more ? 'Mấy môn vừa kể đều' : size === 1 ? 'Môn này' : size === 2 ? 'Cả hai đều' : 'Cả ba đều');
  if (way(ctx) && named.every(course => course.orientation === true)) {
    if (ctx.en) return `${who} ${size === 1 && !more ? 'leans' : 'lean'} towards ${way(ctx)}, the way you like to study.`;
    return `${who} thiên về ${way(ctx)}, đúng kiểu học bạn thích.`;
  }
  const topic = ctx.topics.find(id => lookup(ctx.words, 'topic', id) && named.every(course => array(course.topics).includes(id)));
  if (!topic) return '';
  const label = lower(lookup(ctx.words, 'topic', topic));
  if (ctx.en) return `${who} also ${size === 1 && !more ? 'matches' : 'match'} your interest in ${label}.`;
  return `${who} thuộc mảng ${label} bạn quan tâm.`;
}

function opening(rows, ctx) {
  for (const course of rows) {
    const next = ctx.names(course.opens).slice(0, 2);
    if (!next.length) continue;
    const name = rows.length === 1 ? (ctx.en ? 'It' : 'Môn này') : ctx.name(course);
    return ctx.en ? `${name} also opens the way to ${join(next, true)}.` : `${name} còn mở đường cho ${join(next, false)}.`;
  }
  return '';
}

function needsSentences(courses, ctx) {
  const groups = new Map();
  for (const course of courses) {
    const name = ctx.name(course), before = ctx.names(course.needs);
    if (!name || !before.length) continue;
    // Only an internship insists on its prerequisites; the others usually follow them.
    const strict = Boolean(ctx.words?.strict?.(codeOf(course)));
    const key = `${strict}|${before.join('|')}`;
    if (!groups.has(key)) groups.set(key, {before, strict, names: []});
    groups.get(key).names.push(name);
  }
  const all = [...groups.values()];
  const out = all.slice(0, 2).map(({names, before, strict}, index) => {
    const list = nameList(names, ctx.en), first = nameList(before, ctx.en);
    if (!strict) {
      if (ctx.en) {
        const follows = `${list} usually ${many(names, 'follows', 'follow')} ${first}`;
        return index ? `Likewise, ${follows}.` : `One thing to watch: ${follows}, which you are taking this term.`;
      }
      return index ? `Tương tự, ${list} thường học sau ${first}.`
        : `Riêng ${list} thường học sau ${first}, ${many(before, 'môn', 'những môn')} bạn đang học kỳ này.`;
    }
    if (ctx.en) {
      return `${index ? 'Likewise,' : 'One thing to watch:'} you can only register for ${list} once you have passed ${first} this term.`;
    }
    return index ? `Tương tự, muốn đăng ký ${list} thì bạn cần qua ${first} trước.`
      : `Riêng ${list}, bạn cần qua ${first} trong kỳ này thì mới đăng ký được.`;
  });
  if (all.length > 2) {
    out.push(ctx.en ? 'A few other courses also follow what you are studying now.'
      : 'Vài môn khác cũng nối tiếp các môn bạn đang học.');
  }
  return out;
}

// The codes of the prerequisites a course shares its term with, as names; the code when there is no name.
const sharedWith = (codes, ctx) => [...new Set(array(codes).map(codeOf).filter(Boolean).map(code => ctx.name(code) || code))];
const checkAgain = en => en ? 'check this when you register' : 'bạn kiểm tra lại khi đăng ký';

/* The short reason under one course, from its `studied_with`; '' without it. */
export function togetherNote(codes, words, lang) {
  const ctx = context({}, words, lang);
  const before = sharedWith(codes, ctx);
  if (!before.length) return '';
  const lead = ctx.en ? 'Taken in the same term as' : 'Học cùng kỳ với';
  return `${lead} ${join(before, ctx.en)}, ${checkAgain(ctx.en)}`;
}

// Every such course is named: this is something to check, so no limit on reasons applies.
function togetherSentences(courses, ctx) {
  const groups = new Map();
  for (const course of courses) {
    const name = ctx.name(course), before = sharedWith(course.studied_with, ctx);
    if (!name || !before.length) continue;
    const key = before.join('|');
    if (!groups.has(key)) groups.set(key, {before, names: []});
    groups.get(key).names.push(name);
  }
  return [...groups.values()].map(({before, names}) => {
    const list = join(names, ctx.en);
    const fact = ctx.en ? `${list} ${many(names, 'is', 'are')} taken in the same term as ${join(before, true)}`
      : `${list} học cùng kỳ với ${join(before, false)}`;
    return `${capital(fact)}, ${checkAgain(ctx.en)}.`;
  });
}

function firstText(facts, ctx) {
  const courses = array(facts?.courses).filter(course => ctx.name(course));
  const of = kind => courses.filter(course => course.kind === kind);
  const retakes = of('retake'), required = of('required'), electives = of('elective');
  const first = [requiredPart(required, ctx)];
  if (retakes.length) first.push(...sentences(grouped(retakes, ctx), ctx));

  const second = [];
  if (electives.length) {
    const groups = grouped(electives, ctx);
    const liked = groups.some(group => group.type === 'topic' || group.type === 'way');
    const after = first.some(Boolean);
    if (groups.length === 1 && groups[0].type === 'other') {
      const list = nameList(groups[0].names, ctx.en);
      second.push(ctx.en ? `${after ? 'For the rest, I picked' : 'From the electives, I picked'} ${list}.`
        : `${after ? 'Phần còn lại là môn tự chọn' : 'Về môn tự chọn, tôi chọn cho bạn'}: ${list}.`);
    } else {
      if (after) second.push(ctx.en ? 'The rest are electives.' : 'Phần còn lại là môn tự chọn.');
      else if (ctx.priority === 'direction' && liked) {
        second.push(ctx.en ? 'You care most about your own direction, so I let that guide the electives.'
          : 'Bạn ưu tiên hướng mình thích nên phần tự chọn tôi bám sát theo đó.');
      } else second.push(ctx.en ? 'Here is how I picked your electives.' : 'Về môn tự chọn thì tôi tính thế này.');
      second.push(...sentences(groups, ctx));
    }
  }
  const improve = of('improvement'), graduation = of('graduation'), other = of('other');
  if (improve.length) second.push(...sentences(grouped(improve, ctx), ctx));
  if (graduation.length) {
    const list = nameList(ctx.names(graduation), ctx.en);
    if (facts?.thesis === 'now') {
      second.push(ctx.en ? 'This is also your thesis term, so keep enough time for it.'
        : `Đây cũng là kỳ bạn làm ${list}, nhớ dành thời gian cho phần này.`);
    } else second.push(...sentences(grouped(graduation, ctx), ctx));
  }
  if (other.length) {
    const list = nameList(ctx.names(other), ctx.en);
    second.push(ctx.en ? `I have also put ${list} on the list.` : `Ngoài ra tôi cũng đưa ${list} vào danh sách.`);
  }

  const last = [...needsSentences(courses, ctx), ...togetherSentences(courses, ctx)];
  if (facts?.thesis === 'later') {
    last.push(ctx.en ? 'I am saving the thesis for your last term.' : 'Khóa luận tôi để dành cho kỳ cuối.');
  }
  return [first, second, last].map(part => part.filter(Boolean).join(' ')).filter(Boolean);
}

function changeText(facts, ctx) {
  const added = ctx.names(facts?.added), removed = ctx.names(facts?.removed), later = ctx.names(facts?.later);
  const inList = list => nameList(list, ctx.en);
  const codes = new Set(array(facts?.added).map(codeOf));
  const courses = array(facts?.courses).filter(course => codes.has(course?.code));
  const event = facts?.event, en = ctx.en;
  const head = [];
  if (!added.length && !removed.length) {
    head.push(en ? 'I looked again, and your list stays as it was.' : 'Tôi xem lại rồi, danh sách vẫn giữ nguyên như cũ.');
  } else if (event === 'swapped' && added.length && removed.length) {
    head.push(en ? `I swapped ${inList(removed)} for ${inList(added)}.` : `Tôi đổi ${inList(removed)} sang ${inList(added)}.`);
  } else if (event === 'dropped' && removed.length) {
    head.push(en ? `I took ${inList(removed)} off, as you asked.` : `Tôi đã bỏ ${inList(removed)} theo ý bạn.`);
    if (added.length) head.push(en ? `In the freed space I added ${inList(added)}.` : `Thay vào đó, tôi thêm ${inList(added)}.`);
  } else if (event === 'added' && added.length) {
    head.push(en ? `I added ${inList(added)} to your list.` : `Tôi đã thêm ${inList(added)} vào danh sách.`);
    if (removed.length) head.push(en ? `To make room, I took off ${inList(removed)}.` : `Để có chỗ, tôi bỏ ${inList(removed)}.`);
  } else if (added.length && removed.length) {
    head.push(en ? `I worked it out again: ${inList(added)} ${many(added, 'comes', 'come')} in, and ${inList(removed)} ${many(removed, 'goes', 'go')} out.`
      : `Tôi tính lại thì danh sách có thêm ${inList(added)}, và không còn ${inList(removed)}.`);
  } else if (added.length) {
    head.push(en ? `I worked it out again and added ${inList(added)}.` : `Tôi tính lại và thêm ${inList(added)} vào danh sách.`);
  } else if (ctx.priority === 'light') {
    head.push(en ? `To make this term easier, I took off ${inList(removed)}.` : `Để kỳ này nhẹ hơn, tôi bỏ ${inList(removed)}.`);
  } else {
    head.push(en ? `I worked it out again and took off ${inList(removed)}.` : `Tôi tính lại và bỏ ${inList(removed)} khỏi danh sách.`);
  }
  const reasons = grouped(courses, ctx);
  // The names were just said, so the reason they all share points back to them.
  if (reasons.length === 1 && reasons[0].names.length === added.length
      && ['required', 'topic', 'group', 'way'].includes(reasons[0].type)) {
    // With removals in between, "it" could point at the wrong course.
    reasons[0].subject = removed.length ? (en ? many(added, 'The new one', 'The new ones') : many(added, 'môn mới', 'các môn mới'))
      : en ? many(added, 'It', 'They') : reasons[0].type === 'required' ? 'đây' : many(added, 'môn này', 'các môn này');
  }
  head.push(...sentences(reasons, ctx));

  const rest = [];
  if (later.length) {
    const only = !added.length && later.length === 1 && removed.length === 1 && later[0] === removed[0];
    const list = inList(later);
    if (en) {
      const subject = only ? 'it is a required course' : `${list} ${many(later, 'is a required course', 'are required courses')}`;
      rest.push(`Bear in mind that ${subject}, so you will still have to take ${many(later, 'it', 'them')} in a later term.`);
    } else {
      const subject = only ? 'đây là môn bắt buộc' : `${list} là môn bắt buộc`;
      rest.push(`Có điều ${subject}, nên bạn vẫn phải học ở ${many(later, 'một kỳ', 'các kỳ')} sau.`);
    }
  }
  rest.push(...needsSentences(courses, ctx), ...togetherSentences(courses, ctx));
  return [head, rest].map(part => part.join(' ')).filter(Boolean);
}

export function reasonText(facts, words, lang) {
  const ctx = context(facts, words, lang);
  const changed = ['recomputed', 'swapped', 'dropped', 'added'].includes(facts?.event);
  return (changed ? changeText(facts, ctx) : firstText(facts, ctx)).join('\n\n');
}

/* `topics` and `orientation`: the student's choices that this course matches. `total`: next term with the course. */
export function inviteSentence({course, priority, topics, orientation, opens, credits, total} = {}, words, lang) {
  const ctx = context({priority, topics, orientation}, words, lang);
  const name = ctx.name(course);
  if (!name) return '';
  const en = ctx.en, size = Number.isFinite(credits) && credits > 0 ? credits : 0;
  const bracket = size ? ` (${size} ${en ? (size === 1 ? 'credit' : 'credits') : 'tín chỉ'})` : '';
  let invite = en ? `If you can take on a bit more, I would add ${name}${bracket}`
    : `Nếu bạn gánh thêm được, tôi khuyên học luôn ${name}${bracket}`;
  if (Number.isFinite(total) && total > 0) {
    invite += en ? `, which would bring next term to ${total} credits` : `, khi đó kỳ tới là ${total} tín chỉ`;
  }
  const next = ctx.names(opens).slice(0, 2);
  const topic = ctx.topics.map(id => lower(lookup(words, 'topic', id))).find(Boolean);
  const reasons = [en ? 'It is required, so you have to take it anyway' : 'Đây là môn bắt buộc đằng nào cũng phải qua'];
  if (next.length) reasons.push(en ? `it opens the way to ${join(next, true)}` : `học xong còn mở đường cho ${join(next, false)}`);
  else if (ctx.priority === 'graduation') reasons.push(en ? 'taking it now leaves less for later terms' : 'học sớm thì các kỳ sau nhẹ hơn');
  else if (topic) reasons.push(en ? `it also matches your interest in ${topic}` : `lại đúng mảng ${topic} bạn quan tâm`);
  else if (way(ctx)) reasons.push(en ? `it also leans towards ${way(ctx)}, the way you like to study` : `lại thiên về ${way(ctx)} như bạn thích`);
  return `${invite}. ${reasons.join(en ? ', and ' : ', ')}.`;
}
