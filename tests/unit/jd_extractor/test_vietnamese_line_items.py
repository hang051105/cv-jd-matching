"""18/11/2026: pasted Vietnamese requirement lines are separate items (JD067)."""
from app.services.jd_extractor.structure import segment
from scripts.evaluation_integrity import text_document


def spans(text):
    doc = text_document(text)  # same document shape as the benchmark/runtime text input
    return [doc.canonical_text[s.start:s.end] for s in segment(doc, input_context='REQUIREMENTS')]


def test_capitalised_line_after_complete_line_is_a_new_requirement():
    found = spans('Hiểu biết xác suất thống kê; kinh nghiệm về Machine Learning là lợi thế\n'
                  'Tiếng Anh đọc hiểu tài liệu, viết báo cáo (tương đương TOEIC 650+)\n'
                  'Thành thạo SQL và có kinh nghiệm làm việc với các hệ quản trị CSDL\n'
                  'Có kinh nghiệm sử dụng một trong các công cụ BI: Tableau, Power BI')
    assert 'Tiếng Anh đọc hiểu tài liệu, viết báo cáo (tương đương TOEIC 650+)' in found
    assert any(s.startswith('Có kinh nghiệm sử dụng một trong các công cụ BI') for s in found)
    assert not any('\n' in s for s in found)


def test_colon_headed_list_and_open_line_end_still_wrap():
    found = spans('Tốt nghiệp đại học ngành:\nCông nghệ thông tin / Công nghệ phần mềm\nKhoa học dữ liệu\n'
                  'Hệ thống thông tin')
    assert not any(s == 'Khoa học dữ liệu' for s in found)
    wrapped = spans('Có kinh nghiệm làm việc với các hệ quản trị cơ sở dữ liệu và\nPython hoặc ngôn ngữ tương đương')
    assert len(wrapped) == 1
