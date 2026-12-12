"""A small CSS selector engine for scraper.html_tree (standard library only, no new dependency).

Why: selectors now live in config/selectors.yaml, and the auto-repair AI proposes new ones.
CSS is the language both people and AI models know, so we support the common part of it:

    div                       tag
    #main-pdp-container       id
    .price                    class (several allowed: .a.b)
    [data-testid]             attribute present
    [data-testid="x"]         attribute equals          ^= starts with, $= ends with, *= contains
    [data-testid="a"] b       descendant (any depth)
    div > span                direct child
    :not([href*="/search"])   negation of one simple selector
    a, b                      either (first selector that matches anything wins in select_first)

Anything else (pseudo-classes like :nth-child, sibling combinators + ~) raises SelectorError,
so a selector the engine cannot read is rejected instead of silently matching nothing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from scraper.html_tree import Node

MAX_SELECTOR_LEN = 200


class SelectorError(ValueError):
    """The selector uses syntax this engine does not support."""


@dataclass
class _Simple:
    tag: Optional[str] = None
    ids: list[str] = field(default_factory=list)
    classes: list[str] = field(default_factory=list)
    attrs: list[tuple[str, Optional[str], Optional[str]]] = field(default_factory=list)  # name, op, value
    nots: list["_Simple"] = field(default_factory=list)

    def matches(self, node: Node) -> bool:
        if self.tag and node.tag != self.tag:
            return False
        if any(node.attrs.get("id") != i for i in self.ids):
            return False
        node_classes = node.attrs.get("class", "").split()
        if any(c not in node_classes for c in self.classes):
            return False
        for name, op, value in self.attrs:
            if name not in node.attrs:
                return False
            actual = node.attrs[name]
            if op == "=" and actual != value:
                return False
            if op == "^=" and not actual.startswith(value or ""):
                return False
            if op == "$=" and not actual.endswith(value or ""):
                return False
            if op == "*=" and (value or "") not in actual:
                return False
        return not any(n.matches(node) for n in self.nots)


_IDENT = r"-?[A-Za-z_][\w-]*"
_ATTR_RE = re.compile(r"\[\s*(" + _IDENT + r")\s*(?:([\^$*]?=)\s*(?:\"([^\"]*)\"|'([^']*)'|([\w-]+)))?\s*\]")
_TOKEN_RE = re.compile(r"\s*(>)\s*|\s+")


def _parse_simple(text: str) -> _Simple:
    simple = _Simple()
    pos = 0
    if m := re.match(_IDENT, text):
        simple.tag = m.group(0).lower()
        pos = m.end()
    elif text.startswith("*"):
        pos = 1
    while pos < len(text):
        rest = text[pos:]
        if rest[0] == "#" and (m := re.match("#(" + _IDENT + ")", rest)):
            simple.ids.append(m.group(1))
        elif rest[0] == "." and (m := re.match(r"\.(" + _IDENT + ")", rest)):
            simple.classes.append(m.group(1))
        elif rest[0] == "[" and (m := _ATTR_RE.match(rest)):
            value = next((v for v in m.group(3, 4, 5) if v is not None), None)
            simple.attrs.append((m.group(1), m.group(2), value))
        elif rest.startswith(":not(") and (end := _closing_paren(rest, 4)) > 0:
            simple.nots.append(_parse_simple(rest[5:end].strip()))
            pos += end + 1
            continue
        else:
            raise SelectorError(f"unsupported selector syntax near {rest[:30]!r}")
        pos += m.end()
    return simple


def _closing_paren(text: str, open_at: int) -> int:
    depth = 0
    for i in range(open_at, len(text)):
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        if depth == 0:
            return i
    return -1


def _split_compounds(selector: str) -> list[tuple[str, str]]:
    """'a > b c' -> [('', 'a'), ('>', 'b'), (' ', 'c')]. Brackets and :not(...) are kept whole."""
    parts: list[tuple[str, str]] = []
    buf, depth, comb = "", 0, ""
    i = 0
    while i < len(selector):
        ch = selector[i]
        if ch in "[(":
            depth += 1
        elif ch in "])":
            depth -= 1
        if depth == 0 and (m := _TOKEN_RE.match(selector, i)) and m.end() > i:
            if buf:
                parts.append((comb, buf))
                buf = ""
            comb = ">" if m.group(1) else " "
            i = m.end()
            continue
        if depth == 0 and ch in "+~":
            raise SelectorError("sibling combinators (+ ~) are not supported")
        buf += ch
        i += 1
    if depth != 0:
        raise SelectorError("unbalanced brackets")
    if buf:
        parts.append((comb, buf))
    if not parts or parts[0][0] == ">":
        raise SelectorError("empty selector or leading '>'")
    return [("" if n == 0 else c, s) for n, (c, s) in enumerate(parts)]


@dataclass
class Selector:
    """One parsed selector group (a list of alternatives separated by commas)."""
    source: str
    chains: list[list[tuple[str, _Simple]]]

    def matches(self, node: Node) -> bool:
        return any(_chain_matches(node, chain) for chain in self.chains)


def _chain_matches(node: Node, chain: list[tuple[str, _Simple]]) -> bool:
    comb, simple = chain[-1]
    if not simple.matches(node):
        return False
    if len(chain) == 1:
        return True
    rest = chain[:-1]
    parent = node.parent
    if comb == ">":
        return parent is not None and _chain_matches(parent, rest)
    while parent is not None:                          # descendant: any ancestor
        if _chain_matches(parent, rest):
            return True
        parent = parent.parent
    return False


def compile_selector(selector: str) -> Selector:
    """Parse a selector string. Raises SelectorError for unsupported or oversized input."""
    if not isinstance(selector, str) or not selector.strip():
        raise SelectorError("selector must be a non-empty string")
    if len(selector) > MAX_SELECTOR_LEN:
        raise SelectorError(f"selector longer than {MAX_SELECTOR_LEN} characters")
    chains = []
    for alternative in _split_top_level_commas(selector):
        chains.append([(c, _parse_simple(s)) for c, s in _split_compounds(alternative.strip())])
    return Selector(selector, chains)


def _split_top_level_commas(selector: str) -> list[str]:
    out, buf, depth = [], "", 0
    for ch in selector:
        depth += {"[": 1, "(": 1, "]": -1, ")": -1}.get(ch, 0)
        if ch == "," and depth == 0:
            out.append(buf)
            buf = ""
        else:
            buf += ch
    out.append(buf)
    if any(not part.strip() for part in out):
        raise SelectorError("empty alternative in selector list")
    return out


def select(root: Node, selector: str) -> list[Node]:
    """Every element under `root` (root included) that matches, in page order."""
    compiled = compile_selector(selector)
    return [n for n in root.iter() if compiled.matches(n)]


def select_one(root: Node, selector: str) -> Optional[Node]:
    compiled = compile_selector(selector)
    return next((n for n in root.iter() if compiled.matches(n)), None)


def first_match(root: Node, selectors: list[str]) -> tuple[Optional[Node], Optional[str]]:
    """Try selectors in order; return the first element found and the selector that found it."""
    for sel in selectors:
        node = select_one(root, sel)
        if node is not None:
            return node, sel
    return None, None
