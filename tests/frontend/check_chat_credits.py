"""The number of credits the student presses is a maximum. Intercepted, invented data only.

Run: python -B -m tests.frontend.check_chat_credits [desktop|phone] [scenario ...]
"""

import math
import re
import sys
from urllib.parse import urlsplit

from playwright.sync_api import expect

from tests.frontend.recommendation_chat_fixture import (
    CHIP_ADD,
    NAMES,
    RETRY,
    WITHOUT_STUDYING,
    Server,
    act,
    run,
)

INVITATION = 'Nếu bạn gánh thêm được'
TOTAL_LINE = 'Tổng là'
ELECTIVE_EXTRAS = ('L110', 'M120', 'N130')


class Algorithm(Server):
    """Like the real one, it may go over max_credits by the tolerance the page allows."""

    def pick(self, payload):
        limit = payload['max_credits'] + payload.get('credit_tolerance', 3)
        return super().pick({**payload, 'max_credits': limit})


class ElectivesOnly(Algorithm):
    """Every course that could be added on top of the first list is an elective."""

    def board(self, query):
        board = super().board(query)
        for row in board['courses']['eligible']:
            if row['code'] in ELECTIVE_EXTRAS:
                row['requirement_type'] = 'elective'
        return board

    def recommended(self, code, studying, payload=None):
        course = super().recommended(code, studying, payload)
        if code in ELECTIVE_EXTRAS:
            course['requirement_type'] = 'elective'
        return course

    def alternative_codes(self, payload):
        return list(ELECTIVE_EXTRAS)


class AlternativesFail(Algorithm):
    def route(self, route):
        if urlsplit(route.request.url).path == '/me/recommendations/alternatives':
            self.requests += 1
            self.alternatives.append(route.request.post_data_json)
            route.fulfill(status=503, json={'detail': 'temporary'})
            return
        super().route(route)


def press(chat, credits):
    """Answer the questions up to the number of credits, then ask for the list."""
    chat.settle()
    chat.answer_studying(())
    chat.expect_question('priority')
    chat.choose('balanced')
    chat.expect_question('credits')
    chat.credits(credits)
    chat.stop()
    assert chat.stage() == 'chat', chat.stage()


def shown_totals(chat):
    """The "N courses, M credits" of the next term: the list card and, last, the dock.

    The messages give reasons and state no such total; the later terms have totals of their own.
    """
    dock = chat.planner.locator('.rc-dock strong').inner_text()
    found = []
    said = chat.planner.locator('.rc-msg .rc-said').all_inner_texts()
    assert not [text for text in said if re.search(r'\d+ môn[^\d\n]{1,6}\d+ tín chỉ', text)], said
    for text in (chat.t('list').inner_text(), dock):
        found += re.findall(r'(\d+) môn[^\d\n]{1,6}(\d+) tín chỉ', text)
    assert re.search(r'\d+ tín chỉ', dock), f'no total in the dock: {dock!r}'
    return [(int(count), int(total)) for count, total in found]


def total_lines(chat):
    return chat.planner.locator('.rc-hush', has_text=TOTAL_LINE).all_inner_texts()


def invitations(chat):
    """Each invitation up to its reason, which depends on the course."""
    lines = [line for line in chat.planner.inner_text().split('\n') if INVITATION in line]
    return [re.split(r'(?<=cũng phải qua)(?=[,.])', line)[0] for line in lines]


def invitation(code, total):
    return (f'{INVITATION}, tôi khuyên học luôn {NAMES[code]} (3 tín chỉ), khi đó kỳ tới là {total} tín chỉ. '
            'Đây là môn bắt buộc đằng nào cũng phải qua')


def accept_chip(chat):
    return chat.planner.locator('[data-t="chip"][data-v="this"]')


def below(total, credits):
    return (f'Tổng là {total} tín chỉ, thấp hơn {credits - total} so với mức bạn chọn, '
            f'vì các môn còn chọn được cho kỳ tới không ghép được đúng {credits}.')


# ---------- scenarios ----------

def pressed_number_is_the_maximum(open_chat):
    for credits, count in ((14, 4), (16, 5), (18, 6)):
        server = Algorithm()
        chat = open_chat(server)
        press(chat, credits)
        assert len(server.variants) == 1, server.variants
        payload = server.variants[0]
        assert payload['max_credits'] == credits, (credits, payload['max_credits'])
        assert payload.get('credit_tolerance') == 0, (credits, payload.get('credit_tolerance'))
        assert len(chat.codes()) == count, (credits, chat.codes())
        totals = shown_totals(chat)
        assert len(totals) >= 2, (credits, 'expected the list and the dock', totals)
        assert set(totals) == {(count, 3 * count)} and 3 * count <= credits, (credits, totals)


def lower_total_says_by_how_much_and_why(open_chat):
    for credits, total in ((14, 12), (16, 15), (18, 18)):
        chat = open_chat(Algorithm())
        press(chat, credits)
        expected = [below(total, credits)] if total < credits else []
        assert total_lines(chat) == expected, (credits, total_lines(chat))
        body = chat.page.locator('body').inner_text()
        assert 'được phép lệch' not in body.lower(), (credits, 'tolerance wording on the page')


def invitation_names_one_course_and_waits(open_chat):
    server = Algorithm()
    chat = open_chat(server)
    press(chat, 16)
    assert invitations(chat) == [invitation('L110', 18)], invitations(chat)
    assert chat.codes() == WITHOUT_STUDYING, 'the invited course was added without asking'
    stored = [course['code'] for course in server.state()['list']]
    assert stored == WITHOUT_STUDYING and server.state()['own'] == [], (stored, server.state()['own'])
    assert server.writes == [], server.writes
    expect(accept_chip(chat)).to_have_count(1)
    chat.click(accept_chip(chat))
    assert sorted(chat.codes()) == sorted([*WITHOUT_STUDYING, 'L110']), chat.codes()
    assert server.state()['own'] == ['L110'], server.state()['own']
    assert shown_totals(chat)[-1] == (6, 18), shown_totals(chat)


def no_invitation(chat, server, codes):
    assert chat.codes() == codes, chat.codes()
    assert invitations(chat) == [], invitations(chat)
    expect(accept_chip(chat)).to_have_count(0)
    expect(chat.planner.get_by_role('button', name=RETRY)).to_have_count(0)
    expect(chat.planner.get_by_role('button', name=CHIP_ADD, exact=True)).to_have_count(1)
    # The conversation still goes on.
    before = chat.text()
    chat.say('vì sao tối ưu hóa')
    assert NAMES['H700'] in chat.new_text(before), chat.new_text(before)
    assert chat.codes() == codes and invitations(chat) == [], chat.codes()


def no_invitation_for_a_light_term(open_chat):
    server = Algorithm()
    chat = open_chat(server)
    chat.settle()
    chat.answer_studying(())
    chat.expect_question('priority')
    chat.choose('light')
    chat.stop()
    assert server.state()['settings']['light'] is True
    assert server.variants[-1]['max_credits'] == 14, server.variants[-1]['max_credits']
    assert server.alternatives == [], server.alternatives
    no_invitation(chat, server, WITHOUT_STUDYING[:4])


def no_invitation_when_only_electives_fit(open_chat):
    server = ElectivesOnly()
    chat = open_chat(server)
    press(chat, 16)
    assert [item.get('fill_credits') for item in server.alternatives] == [4], server.alternatives
    no_invitation(chat, server, WITHOUT_STUDYING)


def no_invitation_when_alternatives_fail(open_chat):
    server = AlternativesFail()
    chat = open_chat(server)
    press(chat, 16)
    assert len(server.alternatives) == 1, server.alternatives
    no_invitation(chat, server, WITHOUT_STUDYING)


def no_invitation_when_alternatives_are_empty(open_chat):
    server = Algorithm()
    server.no_alternatives = True
    chat = open_chat(server)
    press(chat, 16)
    assert len(server.alternatives) == 1, server.alternatives
    no_invitation(chat, server, WITHOUT_STUDYING)


def own_addition_may_go_above(open_chat):
    server = Algorithm()
    chat = open_chat(server)
    press(chat, 16)
    before = chat.text()
    chat.say('thêm pháp luật')
    assert sorted(chat.codes()) == sorted([*WITHOUT_STUDYING, 'M120']), chat.codes()
    assert server.state()['own'] == ['M120'] and len(server.variants) == 1, server.state()['own']
    expected = 'Tổng là 18 tín chỉ, cao hơn 2 so với mức bạn chọn.'
    lines = total_lines(chat)
    assert lines[-1] == expected, lines
    new = chat.new_text(before)
    assert expected in new, new
    assert 'không ghép được' not in new and 'vì bạn đã' not in new, new


def changing_credits_recalculates(open_chat):
    server = Algorithm()
    server.sentences['14 tín chỉ'] = act('credits', value=14)
    chat = open_chat(server)
    press(chat, 16)
    for credits, count in ((18, 6), (14, 4)):
        sent = len(server.variants)
        chat.say(f'{credits} tín chỉ')
        assert len(server.variants) == sent + 1, (credits, len(server.variants))
        payload = server.variants[-1]
        assert payload['max_credits'] == credits and payload.get('credit_tolerance') == 0, payload
        assert len(chat.codes()) == count, (credits, chat.codes())
        assert server.state()['settings']['credits'] == credits, server.state()['settings']
        assert shown_totals(chat)[-1] == (count, 3 * count), (credits, shown_totals(chat))


def reload_keeps_number_list_and_invitation(open_chat):
    server = Algorithm()
    chat = open_chat(server)
    press(chat, 14)
    codes, lines = chat.codes(), total_lines(chat)
    assert len(codes) == 4 and lines == [below(12, 14)], (codes, lines)
    assert invitations(chat) == [invitation('J900', 15)], invitations(chat)
    sent = len(server.variants), len(server.alternatives)
    chat.reload()
    assert chat.stage() == 'chat' and chat.codes() == codes, (chat.stage(), chat.codes())
    assert server.state()['settings']['credits'] == 14, server.state()['settings']
    assert total_lines(chat) == lines, total_lines(chat)
    assert invitations(chat) == [invitation('J900', 15)], invitations(chat)
    assert (len(server.variants), len(server.alternatives)) == sent, 'recalculated after the reload'
    assert 'J900' not in chat.codes(), chat.codes()


# ---------- the slider inside the page ----------

SIZES_TO_FIT = ((360, 740), (390, 844), (768, 1024), (1024, 600), (1440, 900))


def slider(chat):
    return chat.question().locator('[data-t="credits-slider"]')


def number(chat):
    return chat.question().locator('.rc-slider-value b')


def button(chat, name):
    return chat.question().locator(f'[data-t="{name}"]')


def to_credits(chat):
    chat.settle()
    chat.answer_studying(())
    chat.expect_question('priority')
    chat.choose('balanced')
    chat.expect_question('credits')


def facts_say(chat, credits):
    terms = math.ceil(65 / credits)  # 55 of 120 credits earned, nothing being studied
    expect(chat.t('facts').locator('[data-t="fact"][data-v="terms"]')).to_contain_text(
        f'Khoảng {terms} kỳ nếu học {credits} tín chỉ mỗi kỳ')


def has_focus(locator):
    return locator.evaluate('node => node === document.activeElement')


def tab_to(chat, locator):
    for _ in range(80):
        if has_focus(locator):
            return
        chat.page.keyboard.press('Tab')
    raise AssertionError(f'Tab never reaches {locator}')


def slider_opens_at_the_default_within_the_limits(open_chat):
    server = Algorithm()
    chat = open_chat(server)
    chat.settle()
    chat.answer_studying(())
    chat.expect_question('priority')
    expect(chat.question().locator('[data-t="other"]')).to_be_visible()
    chat.choose('balanced')
    chat.expect_question('credits')
    expect(slider(chat)).to_have_value('16')
    expect(number(chat)).to_have_text('16')
    expect(slider(chat)).to_have_attribute('min', '10')
    expect(slider(chat)).to_have_attribute('max', '30')
    expect(chat.question().locator('[data-t="option"]')).to_have_count(0)
    expect(chat.question().locator('[data-t="other"]')).to_be_hidden()
    expect(chat.question().locator('[data-t="other-send"]')).to_be_hidden()
    expect(button(chat, 'done')).to_have_text('Tiếp tục')
    facts_say(chat, 16)
    for value in (10, 14, 17, 22, 30, 19):
        slider(chat).fill(str(value))
        expect(number(chat)).to_have_text(str(value))
        facts_say(chat, value)
    chat.click(button(chat, 'credits-plus'))
    facts_say(chat, 20)
    chat.click(button(chat, 'credits-minus'))
    chat.click(button(chat, 'credits-minus'))
    facts_say(chat, 18)
    chat.click(chat.question().locator('[data-t="credits-mark"][data-v="30"]'))
    expect(button(chat, 'credits-plus')).to_be_disabled()
    facts_say(chat, 30)
    # Sliding alone answers nothing.
    chat.expect_question('credits')
    assert server.variants == [], server.variants
    chat.credits(19)
    chat.expect_question('topics')
    expect(chat.question().locator('[data-t="other"]')).to_be_visible()


def slider_comes_back_to_the_last_choice(open_chat):
    chat = open_chat(Algorithm())
    to_credits(chat)
    chat.credits(19)
    chat.expect_question('topics')
    step = chat.t('steps').locator('[data-t="step"][data-v="credits"]')
    chat.click(step if step.is_visible() else button(chat, 'back'))
    chat.expect_question('credits')
    expect(slider(chat)).to_have_value('19')
    expect(number(chat)).to_have_text('19')
    facts_say(chat, 19)


def continue_sends_the_chosen_number_and_skip_the_default(open_chat):
    for skipped, expected in ((False, 19), (True, 16)):
        server = Algorithm()
        chat = open_chat(server)
        to_credits(chat)
        slider(chat).fill('19')
        if skipped:
            chat.skip()
        else:
            chat.click(button(chat, 'done'))
        chat.expect_question('topics')
        chat.stop()
        assert [item['max_credits'] for item in server.variants] == [expected], (skipped, server.variants)
        assert server.state()['settings']['credits'] == expected, server.state()['settings']


def slider_by_keyboard_only(open_chat):
    server = Algorithm()
    chat = open_chat(server)
    to_credits(chat)
    tab_to(chat, slider(chat))
    for key, value in (('End', 30), ('Home', 10), ('ArrowRight', 11), ('ArrowUp', 12), ('ArrowRight', 13),
                       ('ArrowRight', 14), ('ArrowRight', 15), ('ArrowLeft', 14)):
        chat.page.keyboard.press(key)
        expect(number(chat)).to_have_text(str(value))
        facts_say(chat, value)
        assert has_focus(slider(chat)), key
    tab_to(chat, button(chat, 'done'))
    chat.page.keyboard.press('Enter')
    chat.expect_question('topics')
    chat.stop()
    assert server.variants[-1]['max_credits'] == 14, server.variants[-1]


def slider_again_inside_the_chat(open_chat):
    server = Algorithm()
    chat = open_chat(server)
    press(chat, 18)
    chat.edit('credits')
    chat.expect_question('credits')
    expect(slider(chat)).to_have_value('18')
    expect(chat.question().locator('[data-t="option"]')).to_have_count(0)
    expect(chat.question().locator('[data-t="other"]')).to_be_hidden()
    sent = len(server.variants)
    slider(chat).focus()
    for key, value in (('ArrowRight', 19), ('ArrowRight', 20), ('ArrowLeft', 19)):
        chat.page.keyboard.press(key)
        chat.settle()
        expect(number(chat)).to_have_text(str(value))
        assert has_focus(slider(chat)), ('focus left the slider', key)
    for name, value in (('credits-plus', 20), ('credits-minus', 19), ('credits-minus', 18), ('credits-minus', 17)):
        chat.click(button(chat, name))
        expect(number(chat)).to_have_text(str(value))
        assert has_focus(button(chat, name)), ('focus left the button', name)
    box = slider(chat).bounding_box()
    chat.page.mouse.click(box['x'] + box['width'] - 3, box['y'] + box['height'] / 2)
    chat.settle()
    expect(number(chat)).to_have_text('30')
    assert not has_focus(chat.composer), 'focus jumped to the message box'
    assert len(server.variants) == sent, 'recalculated before the button'
    chat.credits(15)
    assert len(server.variants) == sent + 1, server.variants
    assert server.variants[-1]['max_credits'] == 15, server.variants[-1]
    assert server.state()['settings']['credits'] == 15 and len(chat.codes()) == 5, chat.codes()
    expect(chat.t('credits-slider')).to_have_count(0)


def typing_answers_the_open_slider(open_chat):
    server = Algorithm()
    chat = open_chat(server)
    press(chat, 14)
    chat.edit('credits')
    chat.expect_question('credits')
    sent = len(server.variants)
    chat.say('18 tín chỉ')
    assert len(server.variants) == sent + 1, server.variants
    assert server.variants[-1]['max_credits'] == 18, server.variants[-1]
    assert server.state()['settings']['credits'] == 18 and len(chat.codes()) == 6, chat.codes()
    expect(chat.t('credits-slider')).to_have_count(0)


def slider_fits(chat, where):
    failures = []
    for width, height in SIZES_TO_FIT:
        for theme in ('light', 'dark'):
            chat.page.set_viewport_size({'width': width, 'height': height})
            chat.page.evaluate('theme => document.documentElement.dataset.theme = theme', theme)
            chat.settle()
            at = (where, width, height, theme)
            slider(chat).scroll_into_view_if_needed()
            wide = chat.planner.evaluate("""root => [document.documentElement, root,
                ...root.querySelectorAll('.rc-panel, .rc-log, .rc-slider')]
                .filter(node => node.scrollWidth > node.clientWidth + 1)
                .map(node => [node.className || node.tagName, node.scrollWidth, node.clientWidth])""")
            if wide:
                failures.append((at, 'overflow', wide))
            for name in ('credits-slider', 'credits-minus', 'credits-plus', 'done'):
                box = button(chat, name).bounding_box()
                if not box or box['x'] < -1 or box['x'] + box['width'] > width + 1:
                    failures.append((at, name, 'outside', box))
                elif name != 'done' and box['height'] < 44:
                    failures.append((at, name, 'low', box))
            shown = chat.question().locator('[data-t="credits-mark"]:visible').evaluate_all(
                'nodes => nodes.map(n => n.dataset.v)')
            if shown != ['10', '15', '20', '25', '30']:
                failures.append((at, 'marks', shown))
    return failures


def slider_fits_every_width_and_theme(open_chat):
    chat = open_chat(Algorithm())
    to_credits(chat)
    failures = slider_fits(chat, 'before the chat')
    chat.page.set_viewport_size({'width': 1440, 'height': 900})
    chat.settle()
    chat.stop()
    chat.edit('credits')
    chat.expect_question('credits')
    failures += slider_fits(chat, 'in the chat')
    assert not failures, '\n'.join(map(str, failures))


SLIDER = [slider_opens_at_the_default_within_the_limits, slider_comes_back_to_the_last_choice,
          continue_sends_the_chosen_number_and_skip_the_default, slider_by_keyboard_only,
          slider_again_inside_the_chat, typing_answers_the_open_slider]
BOTH = [pressed_number_is_the_maximum, lower_total_says_by_how_much_and_why, *SLIDER]
DESKTOP = [*BOTH, invitation_names_one_course_and_waits, no_invitation_for_a_light_term,
           no_invitation_when_only_electives_fit, no_invitation_when_alternatives_fail,
           no_invitation_when_alternatives_are_empty, own_addition_may_go_above,
           changing_credits_recalculates, reload_keeps_number_list_and_invitation,
           slider_fits_every_width_and_theme]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    chosen = [item for item in argv if item in ('desktop', 'phone')] or ['desktop', 'phone']
    names = [item for item in argv if item not in chosen]
    for size in chosen:
        run(DESKTOP if size == 'desktop' else BOTH, [size], f'chat credits checks ({size})', names)


if __name__ == '__main__':
    main()
