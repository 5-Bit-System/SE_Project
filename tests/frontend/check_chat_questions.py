"""The question screens before the chat: steps, known facts, answers, hints and layout.

Run: python -B -m tests.frontend.check_chat_questions [desktop|phone] [scenario ...]
All data is intercepted and invented (see recommendation_chat_fixture).
"""

import os
import re
import sys

from playwright.sync_api import expect

from tests.frontend.presentation_fixture import click_header_control
from tests.frontend.recommendation_chat_fixture import (
    BLOCKED,
    ELIGIBLE,
    checked,
    missing,
    named,
    run,
    studying_server,
    wait_until,
)

KINDS = ['studying', 'path', 'priority', 'credits', 'topics', 'orientation']
NAMES_VI = ['Đang học', 'Tốt nghiệp', 'Ưu tiên', 'Tín chỉ', 'Chủ đề', 'Kiểu học']
NAMES_EN = ['Studying', 'Graduation', 'Priority', 'Credits', 'Topics', 'Study style']
VIETNAMESE = re.compile('[À-ỹ]')
# The fixture's board has 55 of 120 credits; B200 (3 credits) is ticked as being studied.
# Terms needed for the other 62 credits, by credits per term.
TERMS = {'14': 5, '16': 4, '18': 4}
# The marks of the credits slider, from the fewest to the most a student may choose.
MARKS = ['10', '15', '20', '25', '30']
# Text of a node without its decorative marks or hints.
OWN_TEXT = """(node, drop) => { const copy = node.cloneNode(true);
    copy.querySelectorAll(drop).forEach(item => item.remove());
    return copy.textContent.replace(/\\s+/g, ' ').trim(); }"""


def step(chat, kind):
    return chat.t('steps').locator(f'[data-t="step"][data-v="{kind}"]')


def step_kinds(chat):
    return chat.t('steps').locator('[data-t="step"]').evaluate_all('nodes => nodes.map(n => n.dataset.v)')


def step_names(chat):
    items = chat.t('steps').locator('[data-t="step"]')
    return [items.nth(at).evaluate(OWN_TEXT, '[aria-hidden]') for at in range(items.count())]


def assert_steps(chat, now, done):
    """The bar lists every question; only the open one is current, only answered ones can be pressed."""
    expect(chat.t('steps')).to_have_count(1)
    assert step_kinds(chat) == KINDS, step_kinds(chat)
    assert step_names(chat) == NAMES_VI, step_names(chat)
    current = chat.t('steps').locator('[aria-current="step"]')
    expect(current).to_have_count(1)
    expect(current).to_have_attribute('data-v', now)
    for kind in KINDS:
        if kind in done:
            expect(step(chat, kind)).to_be_enabled()
            expect(step(chat, kind)).to_have_attribute('data-state', 'done')
        else:
            expect(step(chat, kind)).to_be_disabled()
            expect(step(chat, kind)).to_have_attribute('data-state', 'now' if kind == now else 'todo')


def squash(text):
    return re.sub(r'\s+', '', text)


def label_of(chat, value):
    """The words of an option without its hint, ignoring how a number and its unit are spaced."""
    return squash(chat.option(value).evaluate(OWN_TEXT, 'small'))


def slider(chat):
    return chat.question().locator('[data-t="credits-slider"]')


def marks(chat):
    return chat.question().locator('[data-t="credits-mark"]').evaluate_all('nodes => nodes.map(n => n.dataset.v)')


def slider_hint(chat, value):
    """What the slider says under the number once it stands on `value`."""
    slider(chat).fill(value)
    return chat.question().locator('.rc-slider-hint').text_content().strip()


def started(open_chat, server=None):
    server = server or studying_server()
    chat = open_chat(server)
    chat.settle()
    chat.expect_question('studying')
    return server, chat


def without_totals():
    server = studying_server()
    board = server.board
    server.board = lambda query: {**board(query), 'progress': {'total': {'earned_credits': 0, 'required_credits': 0, 'remaining_credits': 0}}}
    return server


def steps(open_chat):
    _, chat = started(open_chat)
    assert_steps(chat, 'studying', [])
    chat.done()
    chat.expect_question('path')
    assert_steps(chat, 'path', ['studying'])
    chat.choose('thesis')
    chat.expect_question('priority')
    assert_steps(chat, 'priority', ['studying', 'path'])
    chat.choose('balanced')
    chat.expect_question('credits')
    assert_steps(chat, 'credits', ['studying', 'path', 'priority'])
    if step(chat, 'studying').is_visible():
        chat.click(step(chat, 'studying'))
        chat.expect_question('studying')
        expect(chat.t('steps').locator('[aria-current="step"]')).to_have_attribute('data-v', 'studying')
        assert checked(chat.option('B200'))
    else:
        assert chat.size == 'phone', 'the step buttons are hidden on a wide screen'


def press_earlier(chat, kind):
    """The step itself, else "Sửa" beside the answer, else "Quay lại" until the question is open.

    Returns whether it jumped there. Below 520px there is only "Quay lại", which walks."""
    edit = chat.t('answers').locator(f'[data-t="answer"][data-v="{kind}"] button')
    if step(chat, kind).is_visible():
        chat.click(step(chat, kind))
    elif edit.is_visible():
        chat.click(edit)
    else:
        assert chat.size == 'phone', 'no step and no edit button on a wide screen'
        for _ in KINDS:
            if chat.asking() == kind:
                break
            chat.click(chat.question().locator('[data-t="back"]'))
        return False
    return True


def go_back_by_step(open_chat):
    server, chat = started(open_chat)
    chat.done()
    chat.pass_path()
    chat.choose('balanced')
    chat.credits(16)
    chat.expect_question('topics')
    jumped = press_earlier(chat, 'priority')
    chat.expect_question('priority')
    assert checked(chat.option('balanced')), 'the earlier answer is marked'
    assert not checked(chat.option('direction'))
    chat.choose('direction')
    if not jumped:  # walking back is walked forward again, with the answer still marked
        chat.expect_question('credits')
        expect(slider(chat)).to_have_value('16')
        chat.credits(16)
    chat.expect_question('topics')  # after a jump: where the student was, not credits again
    chat.stop()
    payload = server.variants[-1]
    assert list(payload['variants']) == ['direction'] and payload['primary_variant'] == 'direction', payload
    assert payload['max_credits'] == 16, payload['max_credits']


def fact(chat, ident):
    return chat.t('facts').locator(f'[data-t="fact"][data-v="{ident}"]')


def facts(open_chat):
    required = sum(row['requirement_type'] == 'required' for row in [*ELIGIBLE, *BLOCKED])
    _, chat = started(open_chat)
    expect(chat.t('facts')).to_have_count(1)
    expect(fact(chat, 'earned')).to_contain_text('55/120 tín chỉ')
    expect(fact(chat, 'required')).to_contain_text(re.compile(rf'(?<!\d){required} môn'))
    # Nothing is subtracted before the studying question is answered: ceil(65 / 16).
    expect(fact(chat, 'terms')).to_contain_text('Khoảng 5 kỳ nếu học 16 tín chỉ mỗi kỳ')
    chat.done()
    chat.pass_path()
    expect(fact(chat, 'terms')).to_contain_text('Khoảng 4 kỳ nếu học 16 tín chỉ mỗi kỳ')  # ceil(62 / 16)
    chat.choose('balanced')
    chat.credits(14)
    expect(fact(chat, 'terms')).to_contain_text('Khoảng 5 kỳ nếu học 14 tín chỉ mỗi kỳ')

    _, chat = started(open_chat, without_totals())
    expect(fact(chat, 'required')).to_have_count(1)
    expect(fact(chat, 'earned')).to_have_count(0)
    expect(fact(chat, 'terms')).to_have_count(0)
    expect(chat.t('facts')).not_to_contain_text(re.compile(r'undefined|NaN|null|\d+/\d+|kỳ nếu'))


def answers(open_chat):
    _, chat = started(open_chat)
    words = {'studying': label_of(chat, 'B200')}
    chat.done()
    words['path'] = label_of(chat, 'thesis')
    chat.choose('thesis')
    words['priority'] = label_of(chat, 'balanced')
    chat.choose('balanced')
    slider(chat).fill('18')
    words['credits'] = squash(chat.question().locator('.rc-slider-value').text_content())
    assert words['credits'] == '18tínchỉ', words['credits']
    chat.credits(18)
    chat.expect_question('topics')
    chat.skip()
    chat.expect_question('orientation')
    rows = chat.t('answers').locator('[data-t="answer"]')
    shown = rows.evaluate_all('nodes => nodes.map(n => n.dataset.v)')
    assert shown == list(words), shown  # each once, the skipped topics not at all
    for at, kind in enumerate(words):
        value = squash(rows.nth(at).locator('p').text_content())
        assert value == words[kind], (kind, value, words[kind])


def hint(chat, value):
    small = chat.option(value).locator('small')
    expect(small).to_have_count(1)
    text = small.text_content().strip()
    assert text, f'empty hint of {value}'
    return text


def hints(open_chat):
    server, chat = started(open_chat)
    chat.done()
    chat.pass_path()
    chat.expect_question('priority')
    texts = {value: hint(chat, value) for value in chat.options()}
    assert list(texts) == ['graduation', 'direction', 'light', 'balanced'], texts
    assert re.search(r'tối đa 14 tín chỉ', texts['light']), texts['light']
    chat.choose('balanced')
    chat.expect_question('credits')
    assert marks(chat) == MARKS, marks(chat)
    for value, terms in TERMS.items():
        said = slider_hint(chat, value)
        assert said == f'Cần khoảng {terms} kỳ để đủ tín chỉ', (value, said)
    chat.credits(16)
    chat.expect_question('topics')
    # B200 is being taken: it drops out of next term and G600, which needs it, comes in.
    pool = {row['code'] for row in ELIGIBLE} - {'B200'} | {'G600'}
    returned = server.choices(server.choice_requests[-1]['course_codes'])['topics']
    codes = {item['id']: item['codes'] for item in returned}
    assert chat.options(), 'no topic offered'
    for value in chat.options():
        count = len(pool & set(codes[value]))
        assert hint(chat, value) == f'{count} môn học được kỳ tới', (value, count, hint(chat, value))

    _, chat = started(open_chat, without_totals())
    chat.done()
    chat.pass_path()
    chat.choose('balanced')
    chat.expect_question('credits')
    assert marks(chat) == MARKS, marks(chat)
    for value in TERMS:
        assert slider_hint(chat, value) == '', (value, slider_hint(chat, value))


def assert_actions_fit(chat, width, height):
    chat.page.set_viewport_size({'width': width, 'height': height})
    chat.settle()
    chat.page.evaluate('window.scrollTo(0, 0)')
    where = (chat.asking(), width, height)
    actions = chat.question().locator('[data-t="question-actions"]')
    expect(actions).to_have_count(1)
    expect(actions).to_be_visible()
    buttons = actions.locator('button:visible')
    assert buttons.count(), where
    boxes = [actions.bounding_box(), *(buttons.nth(at).bounding_box() for at in range(buttons.count()))]
    for box in boxes:
        assert box['x'] >= -1 and box['y'] >= -1, (where, box)
        assert box['x'] + box['width'] <= width + 1 and box['y'] + box['height'] <= height + 1, (where, box)
    covered = buttons.evaluate_all("""nodes => nodes.filter(node => { const box = node.getBoundingClientRect();
        return !node.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2)); })
        .map(node => node.textContent)""")
    assert not covered, (where, 'covered buttons', covered)
    wide = chat.planner.evaluate("""root => [document.documentElement, root, ...root.querySelectorAll('.rc-panel, .rc-log')]
        .filter(node => node.scrollWidth > node.clientWidth + 1)
        .map(node => [node.className || node.tagName, node.scrollWidth, node.clientWidth])""")
    assert not wide, (where, 'horizontal overflow', wide)


def actions_bar(open_chat):
    _, chat = started(open_chat)
    sizes = ((1440, 900), (1536, 730)) if chat.size == 'desktop' else ((390, 844), (360, 740))
    answer = {'studying': chat.done, 'path': chat.skip, 'priority': lambda: chat.choose('balanced'),
              'credits': lambda: chat.credits(16), 'topics': chat.skip, 'orientation': None}
    failures = []
    for kind, go_on in answer.items():
        chat.expect_question(kind)
        for width, height in sizes:
            try:  # Every question and size is measured, so one report names all that do not fit.
                assert_actions_fit(chat, width, height)
            except AssertionError as error:
                failures.append(str(error)[:300])
        chat.page.set_viewport_size({'width': sizes[0][0], 'height': sizes[0][1]})
        chat.settle()
        if go_on:
            go_on()
    assert not failures, '\n'.join(failures)


# Enough real-length names to make the list scroll, some on two lines, some with a long reminder.
LONG_NAMES = [
    'Nhập môn an toàn máy tính', 'Thực tập thực tế phát triển phần mềm', 'Giải tích số', 'Tính toán song song',
    'Một số vấn đề chọn lọc về Trí tuệ nhân tạo', 'Phân tích thống kê nhiều chiều', 'Phương pháp chọn mẫu dữ liệu',
    'Tìm kiếm thông tin', 'Các hệ thống tri thức', 'Mật mã và an toàn dữ liệu', 'Phát triển ứng dụng web',
    'Ngôn ngữ hình thức và ôtômat', 'Xử lí ngôn ngữ tự nhiên và ứng dụng',
    'Một số vấn đề chọn lọc về thị giác máy tính', 'Các phương pháp tối ưu hóa trong học máy và ứng dụng thực tế',
]
LONG_BLOCKED = ['Công nghệ phần mềm', 'Phân tích và thiết kế hệ thống thông tin']
# Text sticking out of its own option, and options lying over each other.
OVERLAPS = """root => {
  const options = [...root.querySelectorAll('.rc-options .rc-option')].filter(node => node.getClientRects().length);
  const boxes = options.map(node => node.getBoundingClientRect());
  const name = node => node.textContent.trim().slice(0, 40);
  const out = options.filter((node, at) => [...node.querySelectorAll('span, small')].some(part => {
    const box = part.getBoundingClientRect();
    return box.height && (box.top < boxes[at].top - 1 || box.bottom > boxes[at].bottom + 1); })).map(name);
  boxes.forEach((a, i) => boxes.slice(i + 1).forEach((b, j) => {
    if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) {
      out.push(`${name(options[i])} / ${name(options[i + 1 + j])}`); } }));
  return out;
}"""


def long_names(open_chat):
    """Two-line options keep their full height when the list is taller than its scroll area."""
    server = studying_server()
    board = server.board

    def crowded(query):
        reply = board(query)
        reply['courses']['eligible'] += [named(f'Z{at}', name) for at, name in enumerate(LONG_NAMES, 100)]
        reply['courses']['blocked'] += [named(f'Z{at}', name, reasons=missing(['Z101'], ['Z104']))
                                        for at, name in enumerate(LONG_BLOCKED, 200)]
        return reply

    server.board = crowded
    _, chat = started(open_chat, server)
    sizes = (((1920, 870), (1440, 900), (1536, 730), (1100, 700), (820, 600)) if chat.size == 'desktop'
             else ((390, 844), (360, 740), (740, 360)))
    answer = {'studying': chat.done, 'path': chat.skip, 'priority': lambda: chat.choose('balanced'),
              'credits': lambda: chat.credits(16), 'topics': chat.skip, 'orientation': None}
    failures = []
    for kind, go_on in answer.items():
        chat.expect_question(kind)
        for width, height in sizes:
            chat.page.set_viewport_size({'width': width, 'height': height})
            chat.settle()
            found = chat.question().evaluate(OVERLAPS)
            if found:
                failures.append(f'{kind} {width}x{height}: {found[:4]}')
            shots = os.environ.get('QUESTION_SHOTS')
            if shots:
                chat.page.screenshot(path=os.path.join(shots, f'{kind}_{width}x{height}.png'))
        chat.page.set_viewport_size({'width': sizes[0][0], 'height': sizes[0][1]})
        chat.settle()
        if go_on:
            go_on()
    assert not failures, '\n'.join(failures)


def assert_english(chat, hinted=()):
    assert step_names(chat) == NAMES_EN, step_names(chat)
    bar = chat.t('steps').text_content()
    assert not VIETNAMESE.search(bar), bar
    titles = chat.t('facts').locator('h3, [data-t="fact"] > span:not([aria-hidden])').all_text_contents()
    assert len(titles) == 4, titles
    values = chat.t('facts').locator('[data-t="fact"] strong').all_text_contents()
    for text in [*titles, *values, *(hint(chat, value) for value in hinted)]:
        assert not VIETNAMESE.search(text), text


def english(open_chat):
    _, chat = started(open_chat)
    click_header_control(chat.page, '[data-language-choice="en"]')
    chat.settle()
    chat.expect_question('studying')
    assert_english(chat)
    expect(fact(chat, 'earned')).to_contain_text('55/120 credits')
    chat.done()
    chat.expect_question('path')
    assert_english(chat)
    chat.pass_path()
    chat.expect_question('priority')
    assert_english(chat, chat.options())
    chat.choose('balanced')
    chat.expect_question('credits')
    assert_english(chat)
    for value, terms in TERMS.items():
        said = slider_hint(chat, value)
        assert said == f'About {terms} terms to finish your credits', (value, said)
    chat.credits(16)
    chat.expect_question('topics')
    assert_english(chat, chat.options())


def keyboard(open_chat):
    _, chat = started(open_chat)
    chat.done()
    chat.pass_path()
    chat.choose('balanced')
    chat.expect_question('credits')
    target = step(chat, 'priority')
    if not target.is_visible():
        assert chat.size == 'phone', 'the step buttons are hidden on a wide screen'
        target = chat.question().locator('[data-t="back"]')  # the only way back below 520px
    expect(target).to_be_visible()
    for _ in range(80):
        chat.page.keyboard.press('Shift+Tab')
        if target.evaluate('node => node === document.activeElement'):
            break
    else:
        raise AssertionError('Tab never reaches the answered step')
    chat.page.keyboard.press('Enter')
    chat.expect_question('priority')
    inside = 'Boolean(document.activeElement?.closest(\'[data-t="question"][data-q="priority"]\'))'
    wait_until(chat.page, lambda: chat.page.evaluate(inside), 'focus inside the reopened question')


SCENARIOS = [steps, go_back_by_step, facts, answers, hints, actions_bar, long_names, english, keyboard]

if __name__ == '__main__':
    run(SCENARIOS, ['desktop', 'phone'], 'Question screens', sys.argv[1:])
