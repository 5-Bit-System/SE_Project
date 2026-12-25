/* "Bạn đã chọn": what the block at the top of the chat says. Pure; the DOM is in
   recommendation-chat-choices-view.mjs. */
const TEXT = {
  vi: {title: 'Bạn đã chọn', closed: 'Thay đổi', open: 'Thu gọn', edit: 'Sửa', choose: 'Chọn', unset: 'Chưa chọn',
    nothing: 'Bạn chưa chọn gì, tôi đang dùng mức mặc định.'},
  en: {title: 'Your choices', closed: 'Change', open: 'Close', edit: 'Edit', choose: 'Choose', unset: 'Not chosen',
    nothing: 'You have not chosen anything, so I am using the defaults.'},
};

export function choicesView({rows, lang} = {}) {
  const T = TEXT[lang] || TEXT.vi;
  const list = rows || [];
  return {
    title: T.title,
    brief: list.filter(row => row.chosen).map(row => row.short || row.value).filter(Boolean).join(' · ') || T.nothing,
    toggle: {closed: T.closed, open: T.open},
    rows: list.map(row => {
      const action = row.chosen ? T.edit : T.choose;
      return {kind: row.kind, label: row.label, value: row.value || T.unset, muted: !row.chosen,
        action, actionLabel: `${action}: ${row.label}`};
    }),
  };
}
