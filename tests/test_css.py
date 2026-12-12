import pytest

from scraper.css import SelectorError, compile_selector, first_match, select, select_one
from scraper.html_tree import parse_html

HTML = """<div id="main"><div class="box price-box" data-testid="lblPrice"><span>Rp83.000</span></div>
<p class="note"><b>Stok:</b><b>12</b></p><a href="https://www.tokopedia.com/shop/item">x</a>
<a href="https://www.tokopedia.com/search?q=a">s</a><section><div><span class="deep">d</span></div></section></div>"""


@pytest.fixture
def root():
    return parse_html(HTML)


def test_testid_attribute(root):
    assert select_one(root, '[data-testid="lblPrice"]').text() == "Rp83.000"


def test_tag_id_class_and_attribute_operators(root):
    assert select_one(root, "#main").tag == "div"
    assert select_one(root, "div.box.price-box").attrs["data-testid"] == "lblPrice"
    assert select_one(root, '[data-testid^="lbl"]') is not None
    assert select_one(root, '[data-testid$="Price"]') is not None
    assert select_one(root, '[data-testid*="Pri"]') is not None
    assert select_one(root, "[data-testid]") is not None
    assert select_one(root, '[data-testid="nope"]') is None


def test_descendant_child_and_not(root):
    assert select_one(root, "#main span.deep").text() == "d"
    assert select_one(root, "section > span") is None          # span is a grandchild, not a child
    assert select_one(root, "section > div > span").text() == "d"
    links = select(root, 'a[href*="tokopedia.com/"]:not([href*="/search"])')
    assert [a.attrs["href"] for a in links] == ["https://www.tokopedia.com/shop/item"]


def test_comma_alternatives_and_first_match(root):
    assert len(select(root, "span.deep, p.note")) == 2
    node, used = first_match(root, ['[data-testid="gone"]', "p.note b"])
    assert used == "p.note b" and node.text() == "Stok:"


@pytest.mark.parametrize("bad", ["", "div + p", "a ~ b", "li:nth-child(2)", "[unclosed", "> div",
                                 "x" * 201, "div, ", "<script>"])
def test_unsupported_syntax_is_rejected(bad):
    with pytest.raises(SelectorError):
        compile_selector(bad)
