"""The bot's words about the list: the model's reasons, the "Bạn đã chọn" block, old stored chats and
the reason a recalculation starts with. Intercepted, invented data only.

Run: python -B -m tests.frontend.check_chat_reply [desktop|phone] [scenario ...]
"""

import json
import sys

from playwright.sync_api import expect

from tests.frontend.check_chat_credits import Algorithm, accept_chip
from tests.frontend.presentation_fixture import click_header_control
from tests.frontend.recommendation_chat_fixture import (
    CHIP_LIGHTER,
    CHIP_WHY,
    NAMES,
    ROWS,
    Server,
    release,
    run,
)

WRITING = 'Đang viết lý do…'
# About as long as the sample approved for the real writer.
WORDS = (
    'Bạn muốn ra trường đúng hạn nên tôi xếp môn bắt buộc còn thiếu lên trước, như Tính toán song song, '
    'Môi trường lập trình Linux và Thực tập thực tế. Cả ba đều thiên về thực hành, đúng kiểu học bạn thích.\n\n'
    'Phần còn lại là môn tự chọn. Xử lí ngôn ngữ tự nhiên và học sâu cùng Tự động hóa đúng mảng bạn quan tâm.\n\n'
    'Khóa luận tôi để dành cho kỳ cuối.'
)


def writer(mode, server=None):
    if server is None:
        server = Server()
        server.no_alternatives = True  # no invitation message after the words
    server.reply_mode, server.reply_text = mode, WORDS
    return server


def bots(chat):
    return chat.planner.locator('.rc-msg.rc-bot')


def paragraphs(node):
    return node.locator('.rc-said p').all_inner_texts()


def with_card(chat):
    return chat.planner.locator('.rc-msg.rc-bot:has(.rc-said, [data-t="writing"])')


def worded(server):
    """The stored bot messages that carry words."""
    return [message for message in server.state()['messages'] if message['who'] == 'bot' and message.get('text')]


def log_top(chat):
    return chat.log.evaluate('node => node.scrollTop')


def answer(chat, server):
    release(server, server.held_replies, lambda route: route.fulfill(json={'text': server.reply_text, 'source': 'llm'}))


def fail(server):
    release(server, server.held_replies, lambda route: route.fulfill(status=503, json={'detail': 'temporary'}))


def press(chat, credits):
    """The questions up to the number of credits, then the first list."""
    chat.settle()
    chat.answer_studying(())
    chat.expect_question('priority')
    chat.choose('balanced')
    chat.expect_question('credits')
    chat.credits(credits)
    chat.stop()
    assert chat.stage() == 'chat', chat.stage()


def swap_first(chat):
    """Swaps the third course on screen for the first one offered."""
    chat.swap(chat.codes()[2])
    chat.choose(chat.options()[0])


# ---------- A: the model's words ----------

def words_arrive_in_the_same_bubble(open_chat):
    server = writer('hold')
    chat = open_chat(server)
    chat.begin()
    writing = chat.t('writing')
    expect(writing).to_have_count(1)
    expect(writing).to_contain_text(WRITING)
    assert len(chat.codes()) == 5 and len(server.held_replies) == 1, (chat.codes(), len(server.held_replies))
    for target in (chat.t('save'), chat.t('choices-toggle'), chat.composer,
                   chat.row(chat.codes()[0]).locator('[data-t="swap"]'),
                   chat.row(chat.codes()[0]).locator('[data-t="drop"]'),
                   chat.planner.get_by_role('button', name=CHIP_WHY, exact=True)):
        expect(target).to_be_enabled()
    bubble = bots(chat).filter(has=chat.page.locator('[data-t="writing"]'))
    bubble.evaluate("node => { node.dataset.mark = 'waiting'; }")
    count, top = bots(chat).count(), log_top(chat)
    listed = chat.t('list').bounding_box()['y']
    server.reply_mode = 'text'
    answer(chat, server)
    expect(writing).to_have_count(0)
    chat.settle()
    marked = chat.planner.locator('.rc-bot[data-mark="waiting"]')
    expect(marked).to_have_count(1)
    assert paragraphs(marked) == WORDS.split('\n\n'), paragraphs(marked)
    assert bots(chat).count() == count, (count, bots(chat).count())
    assert abs(log_top(chat) - top) <= 2, ('the log scrolled', top, log_top(chat))
    moved = chat.t('list').bounding_box()['y'] - listed
    print(f'  [{chat.size}] the list moved {moved:.0f}px', flush=True)
    if chat.size == 'phone':
        assert abs(moved) <= 100, f'the list below the words moved {moved}px'
    assert worded(server)[0]['text'] == WORDS, worded(server)


def no_words_leaves_the_prepared_ones(open_chat):
    prepared = None
    for mode in ('none', 'fail'):
        server = writer(mode)
        chat = open_chat(server)
        chat.begin()
        expect(chat.t('writing')).to_have_count(0)
        said = paragraphs(with_card(chat).first)
        assert said and said != WORDS.split('\n\n') and len(server.replies) == 1, (mode, said, server.replies)
        assert worded(server)[0]['text'] == '\n\n'.join(said), (mode, worded(server))
        assert prepared in (None, said), (prepared, said)
        prepared = said
        expect(chat.planner.get_by_role('button', name='Thử lại')).to_have_count(0)


def request_holds_only_codes_and_ids(open_chat):
    server = writer('text')
    chat = open_chat(server)
    chat.begin(studying=())
    chat.say('tôi thích cơ sở dữ liệu')
    chat.say('18 tín chỉ')
    assert len(server.replies) >= 2, server.replies
    allowed = {'program_id', 'selected_track_id', 'selected_graduation_path_id', 'language', 'event', 'priority',
               'topics', 'orientation', 'courses', 'added', 'removed', 'later', 'thesis'}
    course_keys = {'code', 'kind', 'group', 'topics', 'orientation', 'needs', 'opens'}

    def values(item):
        if isinstance(item, dict):
            for value in item.values():
                yield from values(value)
        elif isinstance(item, list):
            for value in item:
                yield from values(value)
        else:
            yield item

    private = [*NAMES.values(), 'English', '3,45', '3.45', 'gpa', 'credit', 'tín chỉ',
               *[str(value) for value in server.account['account'].values() if isinstance(value, str) and ' ' in value]]
    for body in server.replies:
        assert set(body) <= allowed, set(body) - allowed
        for course in body['courses']:
            assert set(course) <= course_keys and course['code'] in ROWS, course
        for value in values(body):
            assert value is None or isinstance(value, (bool, str)), ('a number was sent', value, body)
            assert not isinstance(value, str) or (value.isascii() and ' ' not in value), ('free text', value)
        dumped = json.dumps(body, ensure_ascii=False).lower()
        found = [word for word in private if word.lower() in dumped]
        assert not found, (found, body)


def one_request_per_change(open_chat):
    server = writer('text')
    server.no_alternatives = False  # the swap needs courses to offer
    chat = open_chat(server)
    chat.begin()
    events = lambda: [body['event'] for body in server.replies]  # noqa: E731
    assert events() == ['first'], events()
    chat.say('18 tín chỉ')
    assert events() == ['first', 'recomputed'], events()
    swap_first(chat)
    assert events() == ['first', 'recomputed', 'swapped'], events()
    chat.drop(chat.codes()[-1])
    assert events() == ['first', 'recomputed', 'swapped', 'dropped'], events()
    code, sentence = next(pair for pair in (('M120', 'thêm pháp luật'), ('P140', 'thêm lập trình song song'))
                          if pair[0] not in chat.codes())
    chat.say(sentence)
    assert code in chat.codes(), (code, chat.codes())
    expected = ['first', 'recomputed', 'swapped', 'dropped', 'added']
    assert events() == expected, events()
    chat.undo()
    assert events() == expected, ('undo asked', events())
    chat.say('giữ học máy')
    assert events() == expected, ('keep asked', events())
    chat.chip(CHIP_WHY)
    assert events() == expected, ('"Vì sao" asked', events())
    chat.save()
    assert events() == expected and server.writes, ('save asked', events())
    stored = [message['text'] for message in worded(server) if WORDS in message['text']]
    chat.reload()
    assert events() == expected, ('opening the page again asked', events())
    expect(chat.t('writing')).to_have_count(0)
    shown = chat.log.inner_text()
    assert stored and all(line in shown for line in WORDS.split('\n\n')), (len(stored), shown)


def leaving_stores_the_prepared_words(open_chat):
    server = writer('hold')
    chat = open_chat(server)
    chat.begin()
    prepared = chat.t('writing').locator('.rc-writing-lines').inner_text()
    chat.reload()
    expect(chat.t('writing')).to_have_count(0)
    stored = worded(server)[0]['text']
    assert stored != WORDS and stored.split() == prepared.split(), (stored, prepared)
    assert paragraphs(with_card(chat).first) == stored.split('\n\n'), paragraphs(with_card(chat).first)
    assert len(server.replies) == 1, server.replies
    server.held_replies.clear()
    # A later change is written without touching the older message.
    server.reply_mode = 'text'
    chat.say('18 tín chỉ')
    assert worded(server)[0]['text'] == stored and WORDS in worded(server)[-1]['text'], worded(server)


def a_second_change_ends_the_first_wait(open_chat):
    server = writer('hold')
    chat = open_chat(server)
    chat.begin()
    first = chat.t('writing').locator('.rc-writing-lines').inner_text()
    chat.say('18 tín chỉ')
    assert len(server.held_replies) == 2, len(server.held_replies)
    expect(chat.t('writing')).to_have_count(1)
    assert paragraphs(with_card(chat).first) == first.split('\n\n') or \
        ' '.join(paragraphs(with_card(chat).first)).split() == first.split(), paragraphs(with_card(chat).first)
    before = chat.log.inner_text()
    late, current = server.held_replies
    server.held_replies.clear()
    late.fulfill(json={'text': 'Lời đến muộn.', 'source': 'llm'})
    chat.settle()
    assert chat.log.inner_text() == before, chat.new_text(before)
    expect(chat.t('writing')).to_have_count(1)
    current.fulfill(json={'text': WORDS, 'source': 'llm'})
    expect(chat.t('writing')).to_have_count(0)
    chat.settle()
    texts = [message['text'] for message in worded(server)]
    assert 'Lời đến muộn.' not in ''.join(texts) and texts[-1].endswith(WORDS), texts
    assert sum(WORDS in text for text in texts) == 1, texts


def switching_language_while_writing(open_chat):
    server = writer('hold')
    chat = open_chat(server)
    chat.begin()
    click_header_control(chat.page, '[data-language-choice="en"]')
    chat.settle()
    expect(chat.t('writing')).to_contain_text('Writing the reasons…')
    assert len(server.replies) == 1, server.replies
    answer(chat, server)
    expect(chat.t('writing')).to_have_count(0)
    chat.settle()
    assert paragraphs(with_card(chat).first) == WORDS.split('\n\n'), paragraphs(with_card(chat).first)
    server.reply_mode = 'text'
    chat.say('18 tín chỉ')
    assert server.replies[-1]['language'] == 'en' and len(chat.codes()) == 6, (server.replies[-1], chat.codes())


def invitation_waits_for_the_words(open_chat):
    for outcome in ('text', 'fail'):
        server = writer('hold', Algorithm())
        chat = open_chat(server)
        press(chat, 16)
        expect(chat.t('writing')).to_have_count(1)
        expect(accept_chip(chat)).to_have_count(0)
        assert 'bạn nên thêm' not in chat.log.inner_text() and 'khuyên học luôn' not in chat.log.inner_text()
        answer(chat, server) if outcome == 'text' else fail(server)
        expect(accept_chip(chat)).to_have_count(1)
        chat.settle()
        assert 'khuyên học luôn' in bots(chat).last.inner_text(), bots(chat).last.inner_text()


def no_invitation_after_the_student_went_on(open_chat):
    server = writer('hold', Algorithm())
    chat = open_chat(server)
    press(chat, 16)
    chat.say('vì sao tối ưu hóa')
    answer(chat, server)
    expect(chat.t('writing')).to_have_count(0)
    chat.settle()
    expect(accept_chip(chat)).to_have_count(0)
    assert 'khuyên học luôn' not in chat.log.inner_text(), chat.log.inner_text()


def starting_over_while_writing(open_chat):
    server = writer('hold')
    chat = open_chat(server)
    chat.begin()
    chat.planner.get_by_role('button', name='Làm mới').first.click()
    chat.page.get_by_role('dialog').get_by_role('button', name='Làm mới').click()
    chat.settle()
    assert server.chat_deletes and chat.stage() == 'intro', (server.chat_deletes, chat.stage())
    late = server.held_replies.pop()
    late.fulfill(json={'text': WORDS, 'source': 'llm'})
    chat.settle()
    assert chat.stage() == 'intro' and 'Khóa luận tôi để dành' not in chat.planner.inner_text()
    assert not server.state() or not server.state()['messages'], server.state()


# ---------- B: the block ----------

def brief(chat):
    return chat.planner.locator('.rc-choices-brief').text_content()


def block_follows_every_change(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    first = chat.choices()
    assert '16' in first['credits'], first
    chat.edit('credits')
    chat.expect_question('credits')
    chat.credits(20)
    edited = chat.choices()
    assert '20' in edited['credits'] and '20' in brief(chat), (edited, brief(chat))
    chat.say('18 tín chỉ')
    typed, typed_brief = chat.choices(), brief(chat)
    assert '18' in typed['credits'] and '18' in typed_brief, (typed, typed_brief)
    chat.chip(CHIP_LIGHTER)
    light = chat.choices()
    assert light['priority'] != typed['priority'] and 'nhẹ' in light['priority'].lower(), (typed, light)
    # A light term fixes the credits: the block shows that number, not the old one.
    assert '14' in light['credits'], light
    assert not any('18' in value for value in light.values()), light
    assert brief(chat) != typed_brief and '18' not in brief(chat), brief(chat)
    chat.undo()
    assert chat.choices() == typed and brief(chat) == typed_brief, (chat.choices(), typed, brief(chat))


def every_row_opens_its_question(open_chat):
    chat = open_chat(Server())
    chat.begin()
    kinds = list(chat.choices())
    assert {'studying', 'priority', 'credits', 'topics', 'orientation', 'path'} <= set(kinds), kinds
    for kind in kinds:
        chat.edit(kind)
        chat.expect_question(kind)
        assert chat.stage() == 'chat', (kind, chat.stage())
        expect(chat.question()).to_be_in_viewport()
        stray = chat.planner.evaluate("""root => [...root.querySelectorAll('button, a')]
            .filter(node => !node.closest('[data-t="choices"]') && /^(Sửa|Edit)( |:|$)/.test(node.textContent.trim()))
            .map(node => node.outerHTML)""")
        assert not stray, (kind, stray)


def block_stays_or_scrolls_away(open_chat):
    chat = open_chat(Server())
    chat.begin()
    chat.say('18 tín chỉ')
    chat.say('vì sao tối ưu hóa')
    chat.chip(CHIP_WHY)
    block = chat.t('choices')

    def edges():
        return chat.log.bounding_box(), block.bounding_box()

    if chat.size == 'desktop':
        for _ in range(3):
            swap_first(chat)
        newest = bots(chat).last
        log, box = edges()
        assert log_top(chat) > 0, 'the log never scrolled'
        assert log['y'] - 12 <= box['y'] <= log['y'] + 12, ('the block left the top', log, box)
        assert newest.bounding_box()['y'] >= box['y'] + box['height'] - 2, (newest.bounding_box(), box)
        chat.say('18 tín chỉ')
        chat.say('vì sao tối ưu hóa')
        log, box = edges()
        assert bots(chat).last.bounding_box()['y'] >= box['y'] + box['height'] - 2, (
            bots(chat).last.bounding_box(), box)
    else:
        chat.log.evaluate('node => { node.scrollTop = node.scrollHeight; }')
        chat.page.wait_for_timeout(200)
        log, box = edges()
        assert box['y'] + box['height'] <= log['y'] + 1, ('the block stayed on the phone', log, box)


def keyboard_and_escape(open_chat):
    chat = open_chat(Server())
    chat.begin()
    toggle = chat.t('choices-toggle')
    toggle.focus()
    chat.page.keyboard.press('Enter')
    expect(toggle).to_have_attribute('aria-expanded', 'true')
    chat.page.keyboard.press('Tab')
    focused = lambda: chat.page.evaluate('[document.activeElement.dataset.t, document.activeElement.dataset.v]')  # noqa: E731
    assert focused() == ['edit', 'studying'], focused()
    chat.page.keyboard.press('Escape')
    expect(toggle).to_have_attribute('aria-expanded', 'false')
    expect(toggle).to_be_focused()
    chat.page.keyboard.press('Space')
    expect(toggle).to_have_attribute('aria-expanded', 'true')
    chat.page.keyboard.press('Tab')
    chat.page.keyboard.press('Tab')
    second = list(chat.choices())[1]
    assert focused() == ['edit', second], focused()
    chat.page.keyboard.press('Enter')
    chat.expect_question(second)
    expect(toggle).to_have_attribute('aria-expanded', 'false')


# ---------- C: a chat stored by the previous version ----------

def old_stored_chat_opens(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    chat.say('vì sao tối ưu hóa')
    state = server.chat()['state']
    pairs = []
    for kind, asked, said in (('studying', 'Kỳ này bạn đang học môn nào?', 'Câu trả lời cũ về môn đang học'),
                              ('priority', 'Bạn ưu tiên điều gì?', 'Câu trả lời cũ về ưu tiên'),
                              ('credits', 'Bạn muốn học mấy tín chỉ?', 'Câu trả lời cũ về tín chỉ')):
        pairs += [{'who': 'bot', 'q': asked}, {'who': 'user', 'text': said, 'edit': kind}]
    listed = next(message for message in state['messages'] if message.get('card'))
    listed['link'] = 'path'
    later = [message['text'] for message in state['messages'] if message.get('text')]
    state['messages'] = [*pairs, *state['messages']]
    codes, sent = chat.codes(), len(server.variants)
    chat.reload()
    assert chat.stage() == 'chat' and chat.codes() == codes, (chat.stage(), chat.codes())
    assert len(server.variants) == sent and len(server.replies) == 1, 'opening the chat asked again'
    shown = chat.log.inner_text()
    assert 'Câu trả lời cũ' not in shown and 'Bạn ưu tiên điều gì?' not in shown, shown
    words = ' '.join(shown.split())
    missing = [text for text in later if ' '.join(text.split()) not in words]
    assert not missing, (missing, shown)
    expect(chat.t('choices')).to_have_count(1)
    assert '16' in chat.choices()['credits'] and 'path' in chat.choices(), chat.choices()
    writes = len(server.chat_writes)
    chat.say('giữ học máy')
    assert len(server.chat_writes) > writes, 'the old chat was not saved back'
    kept = server.state()['messages'][:len(pairs)]
    assert kept == pairs, kept
    chat.reload()
    assert 'Câu trả lời cũ' not in chat.log.inner_text() and chat.codes() == codes


# ---------- D: why the list was worked out again ----------

def recalculations_start_with_the_reason(open_chat):
    server = writer('text')
    server.sentences['14 tín chỉ'] = {'type': 'credits', 'value': 14}
    chat = open_chat(server)
    chat.begin()

    def starts(reason, change):
        before, codes = len(worded(server)), chat.codes()
        change()
        if chat.codes() == codes:  # Nothing moved, so the bot says that instead of a reason for a change.
            reason = 'Tôi xem lại rồi, danh sách vẫn giữ nguyên như cũ.'
        new = [message['text'] for message in worded(server)[before:]]
        assert new and new[0].startswith(reason), (reason, new)
        said = [' '.join(paragraphs(bots(chat).nth(at))) for at in range(bots(chat).count())]
        assert any(text.startswith(reason) for text in said), (reason, said)

    def priority():
        chat.edit('priority')
        chat.expect_question('priority')
        chat.choose('graduation')

    def topics():
        chat.edit('topics')
        chat.expect_question('topics')
        chat.option('databases').click()
        chat.done()

    def path():
        chat.edit('path')
        chat.expect_question('path')
        chat.choose('courses')

    starts('Bạn muốn học ít tín chỉ hơn', lambda: chat.say('14 tín chỉ'))
    starts('Bạn muốn học nhiều hơn', lambda: chat.say('18 tín chỉ'))
    starts('Bạn muốn một kỳ nhẹ nhàng', lambda: chat.chip(CHIP_LIGHTER))
    starts('Bạn muốn ra trường đúng hạn', priority)
    starts('Tôi xem lại danh sách theo sở thích', topics)
    starts('Bạn đổi hướng ra trường', path)


# ---------- E: what the chat is for ----------

def scope_is_introduced_once_and_comes_back(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    scope = chat.t('scope')
    expect(scope).to_have_count(1)
    expect(scope.locator('li').first).to_be_hidden()  # folded, so the list keeps its place
    expect(chat.row(chat.codes()[0])).to_be_in_viewport()
    expect(scope.locator('summary')).to_be_in_viewport()
    if chat.size == 'desktop':
        expect(chat.planner.locator('.rc-said').first).to_be_in_viewport()
    scope.locator('summary').click()
    expect(scope.locator('li')).to_have_count(4)
    expect(scope.get_by_role('button', name='Mở Tra cứu thông tin')).to_be_visible()

    chat.reload()
    expect(chat.t('scope')).to_have_count(1)

    interpreted = []
    chat.page.on('request', lambda request: interpreted.append(request.url)
                 if request.url.endswith('/interpret') else None)
    told = 'Tôi gợi ý danh sách môn cho kỳ tới.'
    said = chat.planner.locator('.rc-msg.rc-bot').filter(has_text=told)
    expect(said).to_have_count(0)
    chat.say('Bạn làm được gì?')
    expect(said).to_have_count(1)
    expect(said).to_be_in_viewport()
    chat.chip('Trợ lý làm được gì?')
    expect(said).to_have_count(2)
    assert interpreted == [], interpreted
    # A later save keeps the conversation without these lines.
    chat.say('vì sao tối ưu hóa')
    stored = json.dumps(server.state()['messages'], ensure_ascii=False)
    assert told not in stored and 'làm được gì' not in stored, stored

    click_header_control(chat.page, 'button[data-language-choice="en"]')
    expect(chat.t('scope').locator('summary')).to_contain_text('What can you ask me?')
    chat.say('what can you do')
    expect(chat.planner.locator('.rc-msg.rc-bot').filter(has_text='I suggest a course list')).not_to_have_count(0)


def scope_entry_is_on_screen_when_the_chat_opens(open_chat):
    for width, height in ((360, 740), (390, 664), (1024, 768), (1440, 900)):
        chat = open_chat(Server())
        chat.page.set_viewport_size({'width': width, 'height': height})
        chat.begin()
        head = chat.t('scope').locator('summary')
        expect(head).to_be_in_viewport(ratio=1)
        expect(chat.row(chat.codes()[0])).to_be_in_viewport()
        assert head.bounding_box()['height'] <= 44, (width, height, head.bounding_box())
        chat.reload()  # a stored chat opens at its end
        expect(head).to_be_in_viewport(ratio=1)
    head.press('Enter')  # keyboard
    expect(chat.t('scope').get_by_role('button', name='Mở Tra cứu thông tin')).to_be_visible()
    expect(chat.planner.locator('#composer')).to_be_in_viewport(ratio=1)


BOTH = [scope_is_introduced_once_and_comes_back, scope_entry_is_on_screen_when_the_chat_opens, words_arrive_in_the_same_bubble, one_request_per_change, a_second_change_ends_the_first_wait,
        block_follows_every_change, every_row_opens_its_question, block_stays_or_scrolls_away,
        old_stored_chat_opens]
DESKTOP = [*BOTH, no_words_leaves_the_prepared_ones, request_holds_only_codes_and_ids,
           leaving_stores_the_prepared_words, switching_language_while_writing, invitation_waits_for_the_words,
           no_invitation_after_the_student_went_on, starting_over_while_writing, keyboard_and_escape,
           recalculations_start_with_the_reason]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    chosen = [item for item in argv if item in ('desktop', 'phone')] or ['desktop', 'phone']
    names = [item for item in argv if item not in chosen]
    for size in chosen:
        run(DESKTOP if size == 'desktop' else BOTH, [size], f'chat reply checks ({size})', names)


if __name__ == '__main__':
    main()
