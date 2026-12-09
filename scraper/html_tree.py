"""A very small HTML reader built on Python's standard library (no extra dependency).

It turns a saved page into a tree of Node objects so parsers can ask questions like
"give me the element whose data-testid is lblPDPDetailProductPrice" or
"give me every <article> inside the review feed". Parsers work on saved HTML strings,
so the same code runs on a live page (page.content()) and on test fixtures.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Callable, Iterator, Optional

# Tags that never have a closing tag; they must not become parents of later content.
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
         "param", "source", "track", "wbr", "path", "circle", "rect", "use", "stop"}
_SKIP_TEXT = {"script", "style", "noscript", "svg"}


@dataclass
class Node:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list["Node | str"] = field(default_factory=list)
    parent: Optional["Node"] = None

    def text(self, sep: str = " ") -> str:
        """All visible text inside this element, whitespace collapsed."""
        parts: list[str] = []

        def walk(node: Node) -> None:
            if node.tag in _SKIP_TEXT:
                return
            for child in node.children:
                if isinstance(child, str):
                    parts.append(child)
                else:
                    walk(child)

        walk(self)
        return " ".join(sep.join(parts).split())

    def iter(self) -> Iterator["Node"]:
        """This element and every element below it, in page order."""
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.iter()

    def find_all(self, pred: Callable[["Node"], bool]) -> list["Node"]:
        return [n for n in self.iter() if pred(n)]

    def find(self, pred: Callable[["Node"], bool]) -> Optional["Node"]:
        return next((n for n in self.iter() if pred(n)), None)

    def by_testid(self, testid: str) -> Optional["Node"]:
        return self.find(lambda n: n.attrs.get("data-testid") == testid)

    def all_by_testid(self, testid: str) -> list["Node"]:
        return self.find_all(lambda n: n.attrs.get("data-testid") == testid)

    def testid_text(self, testid: str) -> Optional[str]:
        node = self.by_testid(testid)
        return node.text() if node else None


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("document")
        self.stack: list[Node] = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        node = Node(tag, {k: (v or "") for k, v in attrs}, parent=self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in _VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        node = Node(tag, {k: (v or "") for k, v in attrs}, parent=self.stack[-1])
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        # Close back to the matching open tag; ignore stray closing tags (browsers do the same).
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.stack[-1].children.append(data)


def parse_html(html: str) -> Node:
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root
