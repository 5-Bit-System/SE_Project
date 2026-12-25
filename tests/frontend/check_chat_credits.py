"""The number of credits the student presses is a maximum. Intercepted, invented data only.

Run: python -B -m tests.frontend.check_chat_credits [desktop|phone] [scenario ...]
"""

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

INVITATION = 'Nếu học được'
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
    chat.choose(str(credits))
    chat.stop()
    assert chat.stage() == 'chat', chat.stage()


def shown_totals(chat):
    """The "N courses, M credits" of the next term: the messages, the list card and, last, the dock.

    The later terms have totals of their own and are not looked at.
    """
    dock = chat.planner.locator('.rc-dock strong').inner_text()
    found = []
    for text in (chat.log.inner_text(), chat.t('list').inner_text(), dock):
        found += re.findall(r'(\d+) môn[^\d\n]{1,6}(\d+) tín chỉ', text)
    assert re.search(r'\d+ tín chỉ', dock), f'no total in the dock: {dock!r}'
    return [(int(count), int(total)) for count, total in found]


def total_lines(chat):
    return chat.planner.locator('.rc-hush', has_text=TOTAL_LINE).all_inner_texts()


def invitations(chat):
    return [line for line in chat.planner.inner_text().split('\n') if INVITATION in line]


def invitation(code, total):
    return (f'Nếu học được {total} tín chỉ, bạn nên thêm {NAMES[code]} (3 tín chỉ), '
            'là môn bắt buộc bạn chưa học.')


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
        assert len(totals) >= 3, (credits, 'expected the message, the list and the dock', totals)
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


BOTH = [pressed_number_is_the_maximum, lower_total_says_by_how_much_and_why]
DESKTOP = [*BOTH, invitation_names_one_course_and_waits, no_invitation_for_a_light_term,
           no_invitation_when_only_electives_fit, no_invitation_when_alternatives_fail,
           no_invitation_when_alternatives_are_empty, own_addition_may_go_above,
           changing_credits_recalculates, reload_keeps_number_list_and_invitation]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    chosen = [item for item in argv if item in ('desktop', 'phone')] or ['desktop', 'phone']
    names = [item for item in argv if item not in chosen]
    for size in chosen:
        run(DESKTOP if size == 'desktop' else BOTH, [size], f'chat credits checks ({size})', names)


if __name__ == '__main__':
    main()
