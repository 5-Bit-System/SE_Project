"""The credits slider of the chat on a page of its own: input, limits, ARIA, mark positions and layout.

Run: python -B -m tests.frontend.check_chat_slider [screenshot folder]
No server: the page and the real files of app/static are intercepted.
"""

import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

STATIC = Path(__file__).resolve().parents[2] / 'app' / 'static'
ORIGIN = 'http://slider.test'
PAGE = """<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="/static/fonts.css"><link rel="stylesheet" href="/static/styles.css">
<link rel="stylesheet" href="/static/themes.css"><link rel="stylesheet" href="/static/recommendation-chat.css">
<link rel="stylesheet" href="/static/recommendation-chat-intro.css">
<link rel="stylesheet" href="/static/recommendation-chat-slider.css">
<style>body { margin: 0; } #recommendation-planner { display: block; max-width: 900px; margin: 0 auto; padding: 16px 12px; }</style>
</head><body><div id="recommendation-planner"><p class="rc-q-title">Bạn muốn học khoảng bao nhiêu tín chỉ?</p></div>
<script type="module">
import {createSlider} from '/static/recommendation-chat-slider.mjs';
window.inputs = [];
const press = (cls, t, action) => {
  const node = document.createElement('button');
  node.type = 'button';
  node.className = cls;
  node.dataset.t = t;
  node.addEventListener('click', action);
  return node;
};
const slider = createSlider({press, onInput: value => window.inputs.push(value)});
document.querySelector('#recommendation-planner').append(slider.node);
const hints = {};
for (let value = 1; value <= 30; value++) hints[value] = `Cần khoảng ${Math.ceil(62 / value)} kỳ để đủ tín chỉ`;
window.view = {min: 6, max: 23, value: 16, marks: [14, 16, 18], unit: 'tín chỉ', hints,
  label: 'Số tín chỉ mỗi kỳ', off: false};
window.show = change => slider.render(Object.assign(window.view, change));
window.read = () => slider.value();
window.show({});
</script></body></html>"""
TYPES = {'.css': 'text/css', '.mjs': 'text/javascript', '.woff2': 'font/woff2'}
# Distance between each visible mark's centre and the thumb centre for its value.
OFFSETS = """() => {
  const input = document.querySelector('[data-t="credits-slider"]');
  const box = input.getBoundingClientRect();
  const thumb = 30;
  return [...document.querySelectorAll('[data-t="credits-mark"]')].filter(m => !m.hidden).map(mark => {
    const at = (mark.dataset.v - input.min) / (input.max - input.min);
    const rect = mark.getBoundingClientRect();
    return {v: Number(mark.dataset.v), off: rect.x + rect.width / 2 - (box.x + thumb / 2 + (box.width - thumb) * at),
            left: rect.left, right: rect.right};
  });
}"""


def serve(route):
    path = route.request.url.removeprefix(ORIGIN).split('?')[0]
    if path == '/':
        return route.fulfill(body=PAGE, content_type='text/html; charset=utf-8')
    file = STATIC / path.removeprefix('/static/')
    if not path.startswith('/static/') or not file.is_file():
        return route.fulfill(status=404, body='')
    route.fulfill(body=file.read_bytes(), content_type=TYPES.get(file.suffix, 'application/octet-stream'))


def open_page(browser, width=900, height=640, **options):
    page = browser.new_page(viewport={'width': width, 'height': height}, **options)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route(f'{ORIGIN}/**', serve)
    page.goto(f'{ORIGIN}/')
    page.locator('[data-t="credits-slider"]').wait_for()
    page.evaluate('document.fonts.ready')
    return page, errors


def state(page):
    return page.evaluate('({value: window.read(), inputs: window.inputs})')


def thumb_point(page, value):
    box = page.locator('[data-t="credits-slider"]').bounding_box()
    return box['x'] + 15 + (box['width'] - 30) * (value - 6) / 17, box['y'] + box['height'] / 2


def behaviour(browser):
    page, errors = open_page(browser)
    slider = page.locator('[data-t="credits-slider"]')
    minus = page.locator('[data-t="credits-minus"]')
    plus = page.locator('[data-t="credits-plus"]')
    number = page.locator('.rc-slider-value b')

    def mark(value):
        return page.locator(f'[data-t="credits-mark"][data-v="{value}"]')


    expect(number).to_have_text('16')
    expect(page.locator('.rc-slider-value')).to_have_text('16 tín chỉ')
    expect(slider).to_have_attribute('aria-label', 'Số tín chỉ mỗi kỳ')
    expect(slider).to_have_attribute('aria-valuetext', '16 tín chỉ, Cần khoảng 4 kỳ để đủ tín chỉ')
    expect(minus).to_have_attribute('aria-label', 'Bớt 1 tín chỉ')
    expect(plus).to_have_attribute('aria-label', 'Thêm 1 tín chỉ')
    expect(mark(16)).to_have_attribute('aria-pressed', 'true')
    assert page.locator('[data-t="credits-mark"]').all_inner_texts() == ['6', '14', '16', '18', '23']
    assert state(page) == {'value': 16, 'inputs': []}

    # Drag, with a render by the caller in the middle: thumb, focus and callbacks stay.
    page.mouse.move(*thumb_point(page, 16))
    page.mouse.down()
    page.mouse.move(*thumb_point(page, 20), steps=8)
    before = state(page)
    assert before['value'] == 20 and before['inputs'][-1] == 20, before
    page.evaluate('window.show({})')
    assert state(page) == before
    expect(slider).to_be_focused()
    page.mouse.move(*thumb_point(page, 18), steps=4)
    page.mouse.up()
    assert state(page)['value'] == 18, state(page)
    expect(number).to_have_text('18')
    expect(slider).to_have_attribute('aria-valuetext', '18 tín chỉ, Cần khoảng 4 kỳ để đủ tín chỉ')
    expect(mark(18)).to_have_attribute('aria-pressed', 'true')
    expect(mark(16)).to_have_attribute('aria-pressed', 'false')

    mark(14).click()
    assert state(page)['value'] == 14 and state(page)['inputs'][-1] == 14
    expect(page.locator('.rc-slider-hint')).to_have_text('Cần khoảng 5 kỳ để đủ tín chỉ')
    plus.click()
    assert state(page)['value'] == 15 and state(page)['inputs'][-1] == 15
    minus.click()
    minus.click()
    assert state(page)['value'] == 13 and state(page)['inputs'][-1] == 13

    slider.focus()
    for key, value in [('ArrowRight', 14), ('ArrowUp', 15), ('ArrowLeft', 14), ('ArrowDown', 13),
                       ('End', 23), ('Home', 6)]:
        page.keyboard.press(key)
        assert state(page)['value'] == value == state(page)['inputs'][-1], (key, state(page))

    # Limits: the button at its end is disabled, and pressing on by keyboard keeps the focus.
    expect(minus).to_be_disabled()
    expect(plus).to_be_enabled()
    count = len(state(page)['inputs'])
    page.keyboard.press('ArrowLeft')
    assert len(state(page)['inputs']) == count
    mark(23).click()
    expect(plus).to_be_disabled()
    page.keyboard.press('Home')
    plus.focus()
    page.evaluate('window.show({value: 22})')
    plus.focus()
    page.keyboard.press('Enter')
    assert state(page)['value'] == 23
    expect(slider).to_be_focused()

    # The caller's value applies only when it differs from the last one it gave.
    count = len(state(page)['inputs'])
    page.evaluate('window.show({value: 17})')
    assert state(page)['value'] == 17
    slider.focus()
    page.keyboard.press('ArrowRight')
    page.evaluate('window.show({})')
    assert state(page)['value'] == 18 and len(state(page)['inputs']) == count + 1

    page.evaluate('window.show({off: true})')
    for locator in [slider, minus, plus, mark(14)]:
        expect(locator).to_be_disabled()
    page.evaluate("window.show({off: false, unit: 'credits', label: 'Credits per term'})")
    expect(minus).to_have_attribute('aria-label', 'One credit less')
    expect(plus).to_have_attribute('aria-label', 'One credit more')
    expect(page.locator('.rc-slider-value')).to_have_text('18 credits')

    assert slider.evaluate('n => getComputedStyle(n).touchAction') == 'pan-y pinch-zoom'
    for locator in [slider, minus, plus, mark(14)]:
        assert locator.bounding_box()['height'] >= 44
    assert not errors, errors
    page.close()


def layout(browser, shots):
    for width in (320, 360, 390, 768, 1536, 1920):
        for theme in ('light', 'dark'):
            page, errors = open_page(browser, width, 420)
            page.evaluate('theme => document.documentElement.dataset.theme = theme', theme)
            page.wait_for_timeout(100)
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), (width, theme)
            marks = page.evaluate(OFFSETS)
            assert [marks[0]['v'], marks[-1]['v']] == [6, 23], (width, marks)
            assert all(abs(item['off']) <= 3 for item in marks), (width, marks)
            assert 16 in [item['v'] for item in marks], (width, marks)
            assert all(a['right'] <= b['left'] + .5 for a, b in zip(marks, marks[1:])), (width, marks)
            card = page.locator('.rc-slider').bounding_box()
            assert marks[0]['left'] >= card['x'] and marks[-1]['right'] <= card['x'] + card['width'], (width, marks)
            if shots:
                page.screenshot(path=str(shots / f'slider-{width}-{theme}.png'),
                                clip={'x': 0, 'y': 0, 'width': width, 'height': 300})
            assert not errors, errors
            page.close()
    # The ends of the range, keyboard focus, disabled and Windows high contrast.
    for name, script, options in [
        ('min', 'window.show({value: 6})', {}),
        ('max-focus', 'window.show({value: 23})', {}),
        ('off', 'window.show({off: true})', {}),
        ('forced', 'window.show({})', {'forced_colors': 'active'}),
    ]:
        page, errors = open_page(browser, 390, 420, **options)
        page.evaluate(script)
        if name == 'max-focus':
            page.keyboard.press('Tab')
            page.locator('[data-t="credits-slider"]').focus()
        assert all(abs(item['off']) <= 3 for item in page.evaluate(OFFSETS)), name
        if shots:
            page.screenshot(path=str(shots / f'slider-{name}.png'), clip={'x': 0, 'y': 0, 'width': 390, 'height': 300})
        assert not errors, errors
        page.close()


def main():
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=True)
        try:
            behaviour(browser)
            layout(browser, shots)
        finally:
            browser.close()
    print('check_chat_slider: ok')


if __name__ == '__main__':
    main()
