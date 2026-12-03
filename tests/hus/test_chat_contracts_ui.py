"""Browser checks of answer versus clarification/missing-source feedback."""

import re

from playwright.sync_api import expect

from tests.hus.test_question_catalog_ui import browser_app as browser_app
from tests.hus.test_question_catalog_ui import page as page
from tools.run_hus_rag_demo import check_displayed_reply


def send(page, question):
    page.locator('#rag-question').fill(question)
    with page.expect_response(lambda r: r.url.endswith('/hus/chat')) as event:
        page.locator('#rag-send').click()
    response = event.value.json()
    check_displayed_reply(page, response)
    return response


def test_unknown_is_visible_and_still_has_a_source(page):
    answer = send(page, 'Tiên quyết MAT2400?')['hus_answer']
    assert answer['facts']['value'] == [None]
    assert answer['facts']['prerequisite_status'] == 'unknown'
    expect(page.locator('#rag-status')).to_contain_text('chưa rõ')
    message = page.locator('.rag-message-assistant').last
    expect(message).to_contain_text('không có tiên quyết')
    link = message.locator('.rag-citations a').first
    expect(link).to_be_visible()
    source = page.request.get(link.get_attribute('href'))
    assert source.ok and source.headers['content-type'] == 'application/pdf'


def test_multifield_and_followup_show_clarification_without_citations(page):
    send(page, 'Số tín chỉ MAT3533?')
    answer = send(page, 'MAT3533 có tên gì, bao nhiêu tín chỉ và tiên quyết gì?')['hus_answer']
    assert answer['status'] == 'needs_clarification'
    assert answer['diagnostic']['code'] == 'unsupported_operation'
    expect(page.locator('#rag-status')).to_contain_text('Yêu cầu này chưa được triển khai')
    expect(page.locator('.rag-message-assistant').last.locator('.rag-citations a')).to_have_count(0)

    page.get_by_role('button', name='Chat mới', exact=True).click()
    answer = send(page, 'Môn đó có bao nhiêu tín chỉ?')['hus_answer']
    assert answer['status'] == 'needs_clarification'
    assert answer['diagnostic']['code'] == 'clarification_required'
    expect(page.locator('#rag-status')).to_contain_text('làm rõ')
    expect(page.locator('.rag-message-assistant').last.locator('.rag-citations a')).to_have_count(0)
    expect(page.locator('#rag-question')).to_have_attribute('aria-describedby', 'rag-single-turn')


def test_no_information_and_basic_reply_have_correct_status(page):
    answer = send(page, 'Số tín chỉ MAT9999?')['hus_answer']
    assert answer['status'] == 'no_information'
    expect(page.locator('.rag-message-assistant').last.locator('.rag-citations')).to_have_count(0)
    expect(page.locator('#rag-status')).to_contain_text('Chưa có thông tin')
    expect(page.locator('#rag-status')).to_contain_text('Dữ liệu hiện có chưa cung cấp thông tin cần hỏi')
    assert send(page, 'Xin chào')['mode'] == 'basic_chat'
    expect(page.locator('#rag-status')).to_contain_text('hội thoại')


def test_credits_show_the_fact_and_one_source_without_review_boilerplate(page):
    page.locator('#rag-major').select_option('computer_science')
    answer = send(page, 'MAT3562E có bao nhiêu tín chỉ?')['hus_answer']
    assert answer['facts']['value'] == 3
    message = page.locator('.rag-message-assistant').last
    expect(message.locator('.rag-message-text')).to_contain_text('Số tín chỉ: 3')
    expect(message).not_to_contain_text('verified theo sign-off')
    expect(message.locator('.rag-citations a')).to_have_count(1)
    expect(message.locator('.rag-citations')).to_contain_text('Trang 12')


def test_english_name_follow_up_keeps_the_course_and_source_in_the_tab(page):
    page.locator('#rag-major').select_option('mathematics_informatics')
    send(page, 'MAT3507 có mấy tín chỉ?')
    answer = send(page, 'Tên tiếng Anh của môn đó là gì?')['hus_answer']
    assert answer['facts']['course_code'] == 'MAT3507' and answer['facts']['value'] == 'Databases'
    message = page.locator('.rag-message-assistant').last
    expect(message.locator('.rag-message-text')).to_contain_text('Tên tiếng Anh: Databases')
    expect(message.locator('.rag-citations a')).to_have_count(1)


def test_offline_name_question_sets_context_for_credits_and_prerequisites(page):
    page.locator('#rag-major').select_option('mathematics')
    first = send(page, 'MAT2307 có tên là gì?')['hus_answer']
    assert first['status'] == 'answered' and first['facts']['field'] == 'name'
    assert first['facts']['value'] == 'Giải tích số 1'
    follow_up = send(page, 'Môn đó mấy tín chỉ và tiên quyết gì?')['hus_answer']
    assert follow_up['facts']['course_code'] == 'MAT2307'
    assert follow_up['facts']['credits'] == 4
    assert follow_up['facts']['prerequisites'] == ['MAT2314\nMAT2316/\nMAT2505/\nMAT2318/\nMAT2319']
    assert follow_up['citations'] == first['citations']


def test_advanced_math_objectives_hide_the_confirmed_pdf_footer(page):
    page.locator('#rag-major').select_option('mathematics')
    page.locator('#rag-question').fill('Mục tiêu đào tạo ngành Toán học hệ tiên tiến là gì?')
    with page.expect_response(lambda r: r.url.endswith('/hus/chat')) as event:
        page.locator('#rag-send').click()
    answer = event.value.json()['hus_answer']
    [citation] = answer['citations']
    assert citation['metadata']['program_version'] == '2008'
    assert citation['pdf_pages'] == [6, 7] and '\n6\n\n<!-- Page 7 -->' in citation['quote']
    message = page.locator('.rag-message-assistant').last
    body = message.locator('.rag-message-text')
    expect(body).to_contain_text('Obtain essential knowledge')
    assert not re.search(r'(?m)^6(?: \[1\])?$', body.inner_text())
    expect(body).not_to_contain_text('<!-- Page')
    expect(message.locator('.rag-citations a')).to_have_attribute(
        'href', re.compile(re.escape(citation['open_url']) + '$'),
    )


def test_career_exclusion_shows_retained_roles_with_one_source(page):
    page.locator('#rag-major').select_option('computer_science')
    answer = send(page, 'Không hỏi giảng dạy, sinh viên ngành KHMTTT ra trường làm việc ở đâu?')['hus_answer']
    [citation] = answer['citations']
    message = page.locator('.rag-message-assistant').last
    body = message.locator('.rag-message-text')
    expect(body).to_contain_text('Làm nghiên cứu viên')
    expect(body).to_contain_text('Làm chuyên gia kĩ thuật')
    expect(body).to_contain_text('Đảm nhiệm các vai trò tư vấn')
    expect(body).not_to_contain_text('giảng dạy')
    expect(message.locator('.rag-citations a')).to_have_count(1)
    assert citation['metadata']['program_version'] == '2023'
