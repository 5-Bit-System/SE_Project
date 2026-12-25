/* "Bạn đã chọn": what the block at the top of the chat says. Pure; the DOM is in
   recommendation-chat-choices-view.mjs. */
const TEXT = {
  vi: {title: 'Bạn đã chọn', closed: 'Thay đổi', open: 'Thu gọn', edit: 'Sửa', choose: 'Chọn', unset: 'Chưa chọn',
    nothing: 'Bạn chưa chọn gì, tôi đang dùng mức mặc định.', byDefault: 'mặc định'},
  en: {title: 'Your choices', closed: 'Change', open: 'Close', edit: 'Edit', choose: 'Choose', unset: 'Not chosen',
    nothing: 'You have not chosen anything, so I am using the defaults.', byDefault: 'default'},
};

export function choicesView({rows, lang} = {}) {
  const T = TEXT[lang] || TEXT.vi;
  const list = rows || [];
  // The graduation option changes the list, so the one in use is shown even when the student never chose it.
  const standing = row => row.kind === 'path' && !row.chosen && row.value ? `${row.value} (${T.byDefault})` : '';
  const chosen = list.filter(row => row.chosen).map(row => row.short || row.value).filter(Boolean);
  const defaults = list.map(standing).filter(Boolean);
  return {
    title: T.title,
    brief: chosen.length ? [...chosen, ...defaults].join(' · ') : [T.nothing, ...defaults].join(' · '),
    toggle: {closed: T.closed, open: T.open},
    rows: list.map(row => {
      const action = row.chosen ? T.edit : T.choose;
      return {kind: row.kind, label: row.label, value: standing(row) || row.value || T.unset, muted: !row.chosen,
        action, actionLabel: `${action}: ${row.label}`};
    }),
  };
}
