from app.services.document_parser.reading_order import order_page_blocks
from app.services.document_parser.types import SourceBlock


def block(text, x0, y0, x1, y1, source_index):
    return SourceBlock(text, source_index, 1, (x0, y0, x1, y1))


def test_single_column_is_top_to_bottom():
    blocks = [block("second", 40, 120, 520, 150, 0), block("first", 40, 60, 520, 90, 1)]
    result = order_page_blocks(blocks, 600)
    assert [item.text for item in result.blocks] == ["first", "second"]
    assert result.column_count == 1


def test_two_columns_are_not_interleaved_by_y_coordinate():
    blocks = [block("R1", 330, 60, 550, 80, 0), block("L1", 40, 60, 250, 80, 1),
              block("R2", 330, 120, 550, 140, 2), block("L2", 40, 160, 250, 180, 3)]
    result = order_page_blocks(blocks, 600)
    assert [item.text for item in result.blocks] == ["L1", "L2", "R1", "R2"]
    assert result.column_count == 2
    assert order_page_blocks(list(reversed(blocks)), 600) == result


def test_full_width_header_middle_heading_footer_split_column_bands():
    blocks = [block("header", 30, 10, 570, 30, 0),
              block("L1", 40, 60, 250, 80, 1), block("L2", 40, 120, 250, 140, 2),
              block("R1", 330, 60, 550, 80, 3), block("R2", 330, 120, 550, 140, 4),
              block("middle", 30, 200, 570, 220, 5),
              block("L3", 40, 250, 250, 270, 6), block("L4", 40, 310, 250, 330, 7),
              block("R3", 330, 250, 550, 270, 8), block("R4", 330, 310, 550, 330, 9),
              block("footer", 30, 750, 570, 770, 10)]
    result = order_page_blocks(blocks, 600)
    assert [item.text for item in result.blocks] == ["header", "L1", "L2", "R1", "R2", "middle", "L3", "L4", "R3", "R4", "footer"]


def test_uncertain_and_invalid_geometry_are_reported_without_dropping_text():
    sparse = [block("left", 40, 50, 220, 70, 0), block("right", 340, 50, 550, 70, 1)]
    assert "LAYOUT_UNCERTAIN" in order_page_blocks(sparse, 600).warnings
    invalid = [SourceBlock("missing bbox", 1), block("first", 0, 0, 100, 10, 0)]
    result = order_page_blocks(invalid, 600)
    assert [item.text for item in result.blocks] == ["first", "missing bbox"]
    assert result.warnings == ("LAYOUT_UNCERTAIN",)


def test_extra_columns_warn_instead_of_claiming_perfect_layout():
    blocks = [block(f"{column}-{row}", x, y, x + 100, y + 20, column * 2 + row)
              for column, x in enumerate([30, 230, 430]) for row, y in enumerate([80, 160])]
    result = order_page_blocks(blocks, 600)
    assert len(result.blocks) == len(blocks)
    assert "LAYOUT_UNCERTAIN" in result.warnings


def test_empty_blocks_are_removed():
    assert order_page_blocks([block("  \n", 0, 0, 100, 10, 0)], 600).blocks == ()
