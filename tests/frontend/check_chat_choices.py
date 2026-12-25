"""The "Bạn đã chọn" block on its own: layout, keyboard, focus and node identity.

Run: python -B -m tests.frontend.check_chat_choices [screenshot-folder]
The page is built here from the real files in app/static; no server is needed.
"""

import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

STATIC = Path(__file__).resolve().parents[2] / 'app' / 'static'
ORIGIN = 'http://choices.test'
SHEETS = re.findall(r'<link rel="stylesheet" href="/static/([^"?]+)', (STATIC / 'index.html').read_text('utf-8'))
if 'recommendation-chat-choices.css' not in SHEETS:
    SHEETS.append('recommendation-chat-choices.css')

ROWS = {
    'vi': [
        ['studying', 'Đang học', 'Giải tích số, Tối ưu hóa, Giải tích 3, Cơ sở dữ liệu, Xác suất thống kê', 'đang học 5 môn'],
        ['priority', 'Ưu tiên', 'Ra trường đúng hạn hoặc sớm hơn', 'Ra trường đúng hạn'],
        ['credits', 'Tín chỉ', '18 tín chỉ', ''],
        ['topics', 'Chủ đề', 'Cấu trúc dữ liệu & Thuật toán, Trí tuệ nhân tạo', '2 chủ đề'],
        ['orientation', 'Kiểu học', '', ''],
    ],
    'en': [
        ['studying', 'Studying', 'Numerical analysis, Optimization, Calculus 3, Databases, Probability and statistics', '5 courses now'],
        ['priority', 'Priority', 'Graduate on time or earlier', 'Graduate on time'],
        ['credits', 'Credits', '18 credits', ''],
        ['topics', 'Topics', 'Data structures & Algorithms, Artificial intelligence', '2 topics'],
        ['orientation', 'Study style', '', ''],
    ],
}

PAGE = """<!doctype html><html lang="vi" data-theme="light"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
%s
</head><body><style>body { margin: 0; } #tab-recommend { display: flex; flex-direction: column; height: 100vh; box-sizing: border-box; padding: 8px; }</style><main>
<div id="tab-recommend" class="tab-content active"><div id="recommendation-planner">
<section class="rc-panel"><div class="rc-log"><div class="rc-thread"></div></div></section>
</div></div></main>
<script type="module">
import {choicesView} from '/static/recommendation-chat-choices.mjs';
import {createChoicesView} from '/static/recommendation-chat-choices-view.mjs';
const press = (cls, t, action) => {
  const node = document.createElement('button');
  node.type = 'button';
  node.className = cls;
  node.dataset.t = t;
  node.addEventListener('click', () => action());
  return node;
};
window.edits = [];
const block = createChoicesView({press, onEdit: kind => window.edits.push(kind)});
const thread = document.querySelector('.rc-thread');
const reply = document.createElement('div');
reply.className = 'rc-msg rc-bot';
reply.innerHTML = '<p></p>';
thread.append(block.node, reply);
window.show = (rows, lang, off) => {
  reply.firstChild.textContent = lang === 'en'
    ? 'You want to graduate on time, so I put the required courses you still need first.'
    : 'Bạn muốn ra trường đúng hạn nên tôi xếp môn bắt buộc còn thiếu lên trước, như Tính toán song song và Môi trường lập trình Linux.';
  const data = rows.map(([kind, label, value, short]) => ({kind, label, value, short, chosen: Boolean(value)}));
  block.render(choicesView({rows: data, lang}), {off});
};
window.ready = true;
</script></body></html>""" % '\n'.join(f'<link rel="stylesheet" href="/static/{name}">' for name in SHEETS)


def serve(route):
    path = route.request.url.removeprefix(ORIGIN).split('?')[0]
    if path == '/':
        return route.fulfill(body=PAGE, content_type='text/html; charset=utf-8')
    file = STATIC / path.removeprefix('/static/')
    if not file.is_file():
        return route.fulfill(status=404, body='')
    kind = 'text/css' if file.suffix == '.css' else 'text/javascript'
    return route.fulfill(body=file.read_bytes(), content_type=f'{kind}; charset=utf-8')


def show(page, lang='vi', off=False, rows=None):
    page.evaluate('([rows, lang, off]) => window.show(rows, lang, off)', [rows or ROWS[lang], lang, off])


def focused(page):
    return page.evaluate('() => [document.activeElement.dataset.t || document.activeElement.tagName, document.activeElement.dataset.v || ""]')


def assert_no_overflow(page, width):
    spill = page.evaluate("""() => [document.documentElement, ...document.querySelectorAll('.rc-log, .rc-choices, .rc-choices *')]
        .filter(n => !n.matches('.rc-choices-brief, .rc-choices-value') && n.clientWidth && n.scrollWidth > n.clientWidth + 1)
        .map(n => n.className || n.tagName)""")
    assert not spill, (width, spill)


def check(page, width, theme, shots):
    page.set_viewport_size({'width': width, 'height': 730})
    page.goto(ORIGIN + '/')
    page.wait_for_function('window.ready')
    page.evaluate('theme => document.documentElement.dataset.theme = theme', theme)
    block = page.locator('[data-t="choices"]')
    toggle = page.locator('[data-t="choices-toggle"]')
    edits = page.locator('[data-t="edit"]')
    lang = 'en' if theme == 'dark' and width in (320, 1536) else 'vi'
    show(page, lang)
    phone = width <= 520

    expect(toggle).to_have_attribute('aria-expanded', 'false')
    expect(edits.first).to_be_hidden()
    closed = block.bounding_box()
    if phone:
        assert toggle.bounding_box()['height'] >= 44, toggle.bounding_box()
    else:
        assert closed['height'] <= 48.5, (width, closed)
        assert toggle.bounding_box()['height'] >= 36
    assert_no_overflow(page, width)
    if shots:
        page.screenshot(path=str(shots / f'choices-{width}-{theme}-closed.png'), animations='disabled')

    # Keyboard: Enter opens, Tab reaches the first row, Escape closes and returns to the toggle.
    toggle.focus()
    page.keyboard.press('Enter')
    expect(toggle).to_have_attribute('aria-expanded', 'true')
    assert toggle.get_attribute('aria-controls') == page.locator('.rc-choices-rows').get_attribute('id')
    expect(edits).to_have_count(5)
    boxes = [edits.nth(at).bounding_box() for at in range(5)]
    rights = [box['x'] + box['width'] for box in boxes]
    assert max(rights) - min(rights) <= 1, rights
    assert all(box['height'] >= (44 if phone else 36) for box in boxes), boxes
    expect(edits.nth(1)).to_have_attribute('aria-label', 'Edit: Priority' if lang == 'en' else 'Sửa: Ưu tiên')
    assert_no_overflow(page, width)
    if shots:
        page.screenshot(path=str(shots / f'choices-{width}-{theme}-open.png'), animations='disabled')
    page.keyboard.press('Tab')
    assert focused(page) == ['edit', 'studying'], focused(page)

    # Rendering again keeps every node, the open state and the focus.
    page.evaluate("() => { window.kept = [...document.querySelectorAll('.rc-choices, .rc-choices *')]; }")
    show(page, lang)
    same = page.evaluate("""() => { const now = [...document.querySelectorAll('.rc-choices, .rc-choices *')];
        return now.length === window.kept.length && now.every((n, i) => n === window.kept[i]); }""")
    assert same
    assert focused(page) == ['edit', 'studying']
    expect(toggle).to_have_attribute('aria-expanded', 'true')

    # Busy: the row buttons are off and the focus stays in the block.
    show(page, lang, off=True)
    expect(edits.first).to_be_disabled()
    assert focused(page)[0] == 'choices-toggle', focused(page)
    show(page, lang)
    expect(edits.first).to_be_enabled()

    edits.nth(2).focus()
    page.keyboard.press('Escape')
    expect(toggle).to_have_attribute('aria-expanded', 'false')
    assert focused(page)[0] == 'choices-toggle'

    page.keyboard.press('Space')
    edits.nth(1).focus()
    page.keyboard.press('Enter')
    assert page.evaluate('window.edits') == ['priority']
    expect(toggle).to_have_attribute('aria-expanded', 'false')
    assert focused(page)[0] == 'choices-toggle'

    # A very long answer stops after three lines and keeps the whole text in its title.
    long = 'Cấu trúc dữ liệu và thuật toán, ' * 30
    show(page, lang, rows=[['topics', 'Chủ đề', long, ''], *ROWS[lang][4:]])
    toggle.click()
    value = page.locator('.rc-choices-value').first
    assert value.get_attribute('title') == long
    assert value.bounding_box()['height'] <= 3 * 20 + 1, value.bounding_box()
    assert_no_overflow(page, width)


def main():
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=True)
        try:
            page = browser.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.route(ORIGIN + '/**', serve)
            for width in (320, 390, 768, 1536):
                for theme in ('light', 'dark'):
                    check(page, width, theme, shots)
                    print(f'ok {width} {theme}', flush=True)
            # High contrast with reduced motion: same behaviour, borders stay, the chevron does not animate.
            page.emulate_media(forced_colors='active', reduced_motion='reduce')
            check(page, 390, 'light', None)
            chevron = page.locator('.rc-choices-chevron')
            assert chevron.evaluate('n => getComputedStyle(n).transitionDuration') == '0s'
            if shots:
                page.screenshot(path=str(shots / 'choices-390-contrast.png'))
            print('ok high contrast, reduced motion', flush=True)
            assert not errors, errors
        finally:
            browser.close()


if __name__ == '__main__':
    main()
