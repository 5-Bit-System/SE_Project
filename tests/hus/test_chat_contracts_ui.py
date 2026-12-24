"""Browser checks of answer versus clarification/missing-source feedback."""

import pytest
from playwright.sync_api import expect

from tests.hus.test_question_catalog_ui import page as page
from tools.run_hus_rag_demo import check_displayed_reply

pytestmark = pytest.mark.ui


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


def test_credits_and_prerequisite_share_a_source(page):
    page.locator('#rag-major').select_option('computer_science')
    answer = send(page, 'môn đại số tuyến tính bao nhiêu tín chỉ, môn tiên quyết là gì')['hus_answer']
    assert answer['facts']['value'] == {'credits': 5, 'prerequisites': [None]}
    message = page.locator('.rag-message-assistant').last
    expect(message).to_contain_text('5 tín chỉ')
    expect(message).to_contain_text('Chưa rõ từ nguồn')
    expect(message.locator('.rag-citation')).to_have_count(1)


def test_multifield_and_followup_show_clarification_without_citations(page):
    unanchored = send(page, 'Môn đó có bao nhiêu tín chỉ?')['hus_answer']
    assert unanchored['status'] == 'needs_clarification'
    expect(page.locator('#rag-status')).to_contain_text('làm rõ')
    expect(page.locator('.rag-message-assistant').last.locator('.rag-citations a')).to_have_count(0)

    send(page, 'Số tín chỉ MAT3533?')
    multifield = send(page, 'MAT3533 có tên gì, bao nhiêu tín chỉ và tiên quyết gì?')['hus_answer']
    assert multifield['status'] == 'needs_clarification'
    expect(page.locator('#rag-status')).to_contain_text('làm rõ')
    assert multifield['diagnostic']['code'] == 'unsupported_operation'
    expect(page.locator('#rag-status')).to_contain_text('Yêu cầu này chưa được triển khai')
    expect(page.locator('.rag-message-assistant').last.locator('.rag-citations a')).to_have_count(0)
    expect(page.locator('#rag-question')).to_have_attribute('aria-describedby', 'rag-single-turn')


def test_curriculum_structure_is_readable_and_cited(page):
    page.locator('#rag-major').select_option('computer_science')
    answer = send(page, 'cho tôi biết khung chương trình gồm những gì')['hus_answer']
    assert answer['facts']['field'] == 'program_groups'
    message = page.locator('.rag-message-assistant').last
    expect(message.locator('.rag-message-text')).to_contain_text(answer['facts']['value'][0]['group_title'])
    expect(message.locator('.rag-citation').first).to_be_visible()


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
    expect(message.locator('.rag-citation')).to_have_count(1)
    expect(message.locator('.rag-citations a')).to_have_count(2)
    expect(message.locator('.rag-citation-title a')).to_have_count(1)
    expect(message.locator('.rag-citation-source-page a')).to_have_text('Trang chương trình trên website Khoa')
    expect(message.locator('.rag-citation-source-page a')).to_have_attribute(
        'href', 'http://mim.hus.vnu.edu.vn/vi/khmt-tt'
    )
    expect(message.locator('.rag-citations')).to_contain_text('Trang 12')
