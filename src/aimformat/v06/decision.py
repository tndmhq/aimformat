"""Apply a retained proposal to the state just before its decision."""

from __future__ import annotations

from collections.abc import Sequence

from .address import Place, locate_text, resolve_address
from .content import grid, rows_of, text_of, wrap
from .registry import MARKS, PARAGRAPHS
from .styles import Rule, Styles, join_declarations
from .tree import Document, Node, block_lines, clone, inline

Unit = tuple[str, str, str]


def state_document(state: list[Unit]) -> Document:
    about = {name: text for part, name, text in state if not part}
    body: list[str] = []
    for part, start, end in (
        ("main", "<main>", "</main>"),
        ("page-parts", '<section id="page-parts">', "</section>"),
        ("aim-comments", "<aim-comments>", "</aim-comments>"),
        ("aim-ranges", "<aim-ranges>", "</aim-ranges>"),
        ("datalist", "", ""),
    ):
        blocks = [text for holder, _, text in state if holder == part]
        if blocks or part == "main":
            body.extend([start, *blocks, end])
    styles = about.get("aim:styles", "")
    return Document(
        "\n".join(
            [
                about.get("aim:html", "<html>"),
                "<head>",
                about.get("aim:head", ""),
                '<style id="styles">',
                styles,
                "</style>",
                "</head>",
                "<body>",
                *body,
                "</body></html>",
            ]
        )
    )


def _width(child: Node | str) -> int:
    return len(text_of(wrap(child)))


def _slice(
    kids: Sequence[Node | str], start: int, stop: int, *, include_end: bool = False
) -> list[Node | str]:
    result: list[Node | str] = []
    at = 0
    for child in kids:
        end = at + _width(child)
        if at == end:
            if start <= at < stop or (include_end and at == stop):
                result.append(child)
        elif start <= at < stop and end <= stop:
            result.append(child)
        elif at < stop and start < end:
            left, right = max(start - at, 0), min(stop - at, end - at)
            if isinstance(child, str):
                result.append(child[left:right])
            elif child.kids:
                cut = Node(child.tag, child.attrs.copy())
                cut.kids = _slice(child.kids, left, right, include_end=include_end and end == stop)
                result.append(cut)
        at = end
    return result


def _replace(block: Node, start: int, stop: int, kids: list[Node | str], inherit: bool) -> None:
    at = 0
    for index, child in enumerate(block.kids):
        end = at + _width(child)
        structural = isinstance(child, Node) and (
            child.tag == "a"
            or "id" in child.attrs
            or any(a.startswith("data-") for a in child.attrs)
        )
        if isinstance(child, Node) and child.kids and child.tag in (*MARKS, "a"):
            contains = at <= start < stop <= end or at < start == stop < end
            if inherit and at <= start < end < stop:
                tail = _slice(block.kids, stop, sum(map(_width, block.kids)), include_end=True)
                _replace(child, start - at, end - at, kids, inherit)
                block.kids = [*block.kids[: index + 1], *tail]
                return
            if contains and (inherit or structural):
                _replace(child, start - at, stop - at, kids, inherit)
                return
        at = end
    block.kids = [
        *_slice(block.kids, 0, start, include_end=start < stop),
        *kids,
        *_slice(block.kids, stop, at, include_end=True),
    ]


def _insert(parent: Node, after: Node | None, nodes: Sequence[Node]) -> None:
    at = parent.kids.index(after) + 1 if after else 0
    for node in nodes:
        node.up = parent
    parent.kids[at:at] = nodes


def _drop(node: Node) -> None:
    if node.up is None:
        raise ValueError("a block has no flow")
    node.up.kids.remove(node)


def _block(doc: Document, address: str) -> Node:
    if not (node := doc.at(address)):
        raise ValueError(f"{address} was not there")
    return node


def _quote(node: Node, change: Node, words: str) -> tuple[int, int]:
    found = locate_text(text_of(node), words, change.get("n"), change.get("pos"))
    if not isinstance(found, tuple):
        raise ValueError(f"its quote does not resolve: {found.detail}")
    return found


def _marks(block: Node) -> None:
    from .lint import nest

    block.kids = nest(block.kids)


def _anchored(node: Node) -> bool:
    return node.tag == "aside" or node.tag == "figure" and "--wrap" in node.look


def _new_blocks(doc: Document, change: Node, payload: list[Node]) -> None:
    address = change.get("in")
    after = change.get("after")
    if address and (holder := doc.at(address)) is not None and holder.tag in ("tr", "table"):
        if len(payload) != 1 or payload[0].tag != "table":
            raise ValueError("row and cell additions have no table payload")
        rows = rows_of(payload[0])
        if holder.tag == "tr":
            if len(rows) != 1:
                raise ValueError("a row addition has the wrong number of rows")
            _insert(
                holder,
                None if after == "c0" else _block(doc, f"{address} {after}"),
                rows[0].elements(),
            )
        elif after.startswith("r"):
            anchor = None if after == "r0" else _block(doc, f"{address} {after}")
            _insert((anchor.up if anchor is not None else holder) or holder, anchor, rows)
        else:
            _add_columns(holder, rows, after)
        return
    anchor = _block(doc, after) if after else None
    parent = (anchor.up if anchor else doc.at(address)) or doc.main
    if anchor is not None:
        for sibling in parent.kids[parent.kids.index(anchor) + 1 :]:
            if isinstance(sibling, str):
                continue
            if not _anchored(sibling):
                break
            anchor = sibling
    _insert(parent, anchor, payload)


def _add_columns(table: Node, rows: list[Node], after: str) -> None:
    if not after.startswith("c") or not after[1:].isdigit() or len(after) > 6:
        raise ValueError("bad added column address")
    column = int(after[1:])
    places = grid(table)[0]
    at: dict[int, Node] = {}
    for (y, x), cell in places.items():
        if x <= column:
            at[y] = cell
    for y, (row, added) in enumerate(zip(rows_of(table), rows, strict=True), 1):
        if not added.elements() and y in at:
            cell = at[y]
            cell.attrs["colspan"] = str(cell.number("colspan") + 1)
        else:
            _insert(row, at.get(y), added.elements())
    group = next((child for child in table.elements() if child.tag == "colgroup"), None)
    if group is not None:
        declared = group.elements()
        next_col = Node("col", declared[column - 1].attrs.copy() if column else {})
        _insert(group, declared[column - 1] if column else None, [next_col])


def _whole_format(doc: Document, node: Node, change: Node) -> None:
    style = change.get("as")
    if node.tag in PARAGRAPHS and style:
        node.tag = style if style in PARAGRAPHS else doc.styles.element(style)
    classes = [style] if style and style not in (*PARAGRAPHS, "none") else []
    classes.extend(change.classes)
    for name, value in (
        ("class", " ".join(classes)),
        *((a, change.get(a)) for a in ("style", "dir", "data-look")),
    ):
        if value:
            node.attrs[name] = value
        else:
            node.attrs.pop(name, None)


def _word_edits(block: Node, change: Node) -> list[tuple[int, int, list[Node | str]]]:
    parts = [k for k in change.kids if isinstance(k, str) or k.tag != "aside"]
    quoted = "".join(text_of(wrap(k)) for k in parts if isinstance(k, str) or k.tag != "ins")
    start, stop = _quote(block, change, quoted)
    if change.get("kind") == "format":
        kids = [
            k.kids if isinstance(k, Node) and k.tag == "span" and not k.attrs else [k]
            for k in parts
        ]
        return [(start, stop, [k for group in kids for k in group])]
    edits: list[tuple[int, int, list[Node | str]]] = []
    at = start
    for part in parts:
        if isinstance(part, Node) and part.tag == "ins":
            if edits and edits[-1][1] == at:
                a, b, inserted = edits[-1]
                edits[-1] = (a, b, [*inserted, *part.kids])
            else:
                edits.append((at, at, part.kids))
            continue
        end = at + _width(part)
        if isinstance(part, Node) and part.tag == "del":
            if edits and edits[-1][:2] == (at, at):
                edits[-1] = (at, end, edits[-1][2])
            else:
                edits.append((at, end, []))
        at = end
    return edits


def _edit_words(doc: Document, block: Node, change: Node) -> None:
    inherit = change.get("kind") != "format"
    for left, right, inserted in reversed(_word_edits(block, change)):
        _replace(block, left, right, inserted, inherit)
    if inherit:
        top = _top(block)
        if top.up is not None:
            notes = [clone(n) for n in change.elements() if n.tag == "aside"]
            _insert(top.up, top, notes)
    _marks(block)
    _drop_lost_notes(doc)


def _top(node: Node) -> Node:
    while node.up is not None and node.up.tag not in ("main", "section"):
        node = node.up
    return node


def _drop_lost_notes(doc: Document) -> None:
    wanted = {
        n.get("href")[1:]
        for n in doc.main.walk()
        if n.tag == "a" and n.classes[:1] in (["fn"], ["en"])
    }
    for node in doc.main.elements():
        if node.tag == "aside" and node.get("id") not in wanted:
            _drop(node)


def _order_notes(doc: Document) -> None:
    notes = {n.get("id"): n for n in doc.main.elements() if n.tag == "aside"}
    for block in doc.main.elements():
        if block.tag == "aside":
            continue
        ordered = [
            notes[n.get("href")[1:]]
            for n in block.walk()
            if n.tag == "a" and n.classes[:1] in (["fn"], ["en"]) and n.get("href")[1:] in notes
        ]
        for note in ordered:
            _drop(note)
        _insert(doc.main, block, ordered)


def _split(doc: Document, block: Node, change: Node) -> None:
    if block.up is None:
        raise ValueError("split has no flow")
    _, stop = _quote(block, change, change.get("on"))
    parts = change.elements()
    if len(parts) not in (1, 2):
        raise ValueError("split has no second paragraph")
    second = clone(parts[-1])
    end = len(text_of(block))
    second.kids = _slice(block.kids, stop, end, include_end=True)
    block.kids = _slice(block.kids, 0, stop)
    if len(parts) == 2:
        block.tag, block.attrs = parts[0].tag, {**parts[0].attrs, "id": block.get("id")}
    _insert(block.up, block, [second])


def _join(block: Node, nodes: tuple[Node, ...]) -> None:
    if block.up is None:
        raise ValueError("join has no flow")
    if block.tag == "td":
        if len(nodes) < 2:
            raise ValueError("join has no second cell")
        if any(node.up is not block.up for node in nodes):
            raise ValueError("rectangular cell merge cannot be projected")
        block.attrs["colspan"] = str(sum(n.number("colspan") for n in nodes))
        for cell in nodes[1:]:
            block.kids.extend(cell.kids)
            _drop(cell)
        return
    siblings = block.up.elements()
    second = next((n for n in siblings[siblings.index(block) + 1 :] if not _anchored(n)), None)
    if second is None or second.tag not in PARAGRAPHS:
        raise ValueError("join has no next paragraph")
    block.tag, block.attrs = second.tag, {**second.attrs, "id": block.get("id")}
    block.kids.extend(second.kids)
    _drop(second)
    _marks(block)


def expected_state(state: list[Unit], change: Node) -> list[Unit]:
    """Project the proposal, without using any asserted event after-values."""
    doc = state_document(state)
    kind, what = change.get("kind"), change.get("of")
    if kind == "add":
        _new_blocks(doc, change, [clone(k) for k in change.elements()])
    elif what:
        if kind == "format" and doc.styles.target_carrier(what) is not None:
            styles = doc.styles
            rules: list[Rule] = []
            inserted = False
            for rule in styles.rules:
                if what in rule.selectors or rule.head == what:
                    if not inserted:
                        rules.append(Rule(what, join_declarations(change.style), rule.line))
                        inserted = True
                    rule.selectors = [selector for selector in rule.selectors if selector != what]
                    if rule.selectors:
                        rules.append(rule)
                else:
                    rules.append(rule)
            styles.rules = rules
            assert doc.style_node is not None
            doc.style_node.raw = styles.text()
            del doc.styles
        else:
            place = resolve_address(
                doc,
                what,
                to=change.get("to"),
                on=change.attrs.get("on"),
                end=change.attrs.get("end"),
                whole=True,
            )
            if not isinstance(place, Place):
                raise ValueError(place.detail)
            block, members = place.node, place.members
            if kind == "format":
                for node in members:
                    _whole_format(doc, node, change)
            elif kind == "join":
                _join(block, members)
            elif kind == "delete":
                if place.column and not place.row and not place.block:
                    cells = grid(block)[0]
                    for cell in {c for (_, x), c in cells.items() if x == place.column}:
                        _drop(cell)
                    for group in (k for k in block.elements() if k.tag == "colgroup"):
                        _drop(group.elements()[place.column - 1])
                else:
                    for node in members:
                        _drop(node)
                _drop_lost_notes(doc)
            elif kind == "move":
                moved = list(members)
                for node in moved:
                    _drop(node)
                _new_blocks(doc, change, moved)
            else:
                raise ValueError("unknown structural effect")
    else:
        block = _block(doc, change.get("in"))
        if kind == "split":
            _split(doc, block, change)
        else:
            _edit_words(doc, block, change)
    _order_notes(doc)
    result = doc.units()
    result.extend(u for u in state if u[1] == "aim:source")
    return result


def _unchanged_words(before: Node, after: Node, change: Node) -> bool:
    if before.tag != after.tag or before.attrs != after.attrs:
        return False
    old, new = text_of(before), text_of(after)
    spans = [(a, b) for a, b, _ in _word_edits(before, change)]
    if not spans:
        return False
    if change.get("kind") == "format" and old != new:
        return False
    start, stop = spans[0][0], spans[-1][1]
    suffix = len(old) - stop
    boundary = len(new) - suffix
    if boundary < start or not new.startswith(old[:start]) or not new.endswith(old[stop:]):
        return False

    def equal(a: int, b: int, offset: int) -> bool:
        return inline(_slice(before.kids, a, b)) == inline(
            _slice(after.kids, offset, offset + b - a)
        )

    if not equal(0, start, 0) or not equal(stop, len(old), boundary):
        return False
    at = start
    for (_, left), (right, _) in zip(spans, spans[1:], strict=False):
        if left == right:
            continue
        while 0 <= (at := new.find(old[left:right], at, boundary)) and not equal(left, right, at):
            at += 1
        if at < 0:
            return False
        at += right - left
    return True


def _check_tweak(before: list[Unit], after: list[Unit], change: Node, keys: set[str]) -> None:
    kind = change.get("kind")
    if kind == "add":
        # A replacement payload occupies the same newly added units. A table
        # reshaping is a different operation.
        if change.get("in"):
            raise ValueError("a tweak changes a table addition")
        return
    if kind not in ("", "format"):
        raise ValueError(f"a tweak changes the {kind} operation")
    first, latest = state_document(before), state_document(after)
    target = change.get("of") or change.get("in")
    if kind == "format" and first.styles.target_carrier(target) is not None:
        if keys != {"aim:styles"}:
            raise ValueError("a tweak changes another target")
        old_rules = [r.text() for r in first.styles.rules if r.head != target]
        new_rules = [r.text() for r in latest.styles.rules if r.head != target]
        if old_rules != new_rules or not any(r.head == target for r in latest.styles.rules):
            raise ValueError("a tweak changes another rule")
        return
    old, actual = _block(first, target), _block(latest, target)
    if keys != {_top(old).get("id")}:
        raise ValueError("a tweak changes another target")
    if change.get("of"):
        paint = {"class", "style", "dir", "data-look"}
        same = inline(old.kids) == inline(actual.kids) and {
            k: v for k, v in old.attrs.items() if k not in paint
        } == {k: v for k, v in actual.attrs.items() if k not in paint}
        same &= old.tag == actual.tag or old.tag in PARAGRAPHS and actual.tag in PARAGRAPHS
    else:
        same = _unchanged_words(old, actual, change)
    if not same:
        raise ValueError("a tweak changes material outside the proposed edit")
    if actual.up is not None:
        container = _top(actual)
        if container is not actual:
            actual.up.kids[actual.up.kids.index(actual)] = old
            if block_lines(container) != block_lines(_top(old)):
                raise ValueError("a tweak changes material outside the proposed block")


def verify_decision(
    before: list[Unit], after: list[Unit], change: Node, events: list[dict]
) -> None:
    expected = expected_state(before, change)
    targets = {e["target"] for e in events if "action" in e}

    def values(units: list[Unit]) -> dict[str, tuple[str, str]]:
        result = {}
        for part, key, text in units:
            if key == "aim:styles" and change.get("kind") == "format":
                styles = Styles(text)
                # Grouping is the writer's choice (§4.2). Compare the complete
                # declarations of every selector, including empty definitions.
                selectors = []
                for name in sorted(styles.with_selector):
                    declarations = {
                        key: value
                        for rule in styles.rules
                        if name in rule.selectors
                        for key, value in rule.decls
                    }
                    body = join_declarations(list(declarations.items()))
                    selectors.append(f"{name}{{{body}}}")
                text = "\n".join(
                    selectors + [rule.text() for rule in styles.rules if not rule.selectors]
                )
            result[key] = (part, text)
        return result

    previous = values(before)
    projected = values(expected)
    changed = {
        key for key in previous.keys() | projected.keys() if previous.get(key) != projected.get(key)
    }
    if change.get("kind") == "move":
        changed.update(
            e["target"]
            for e in events
            if e.get("action") == "move" and e["target"] in {u[1] for u in expected}
        )
    if targets != changed:
        raise ValueError("the batch touches different targets than the proposal")
    actual = values(after)
    different = {key for key in changed if projected.get(key) != actual.get(key)}
    order = [u[1] for u in expected if u[1] in actual]
    if order != [u[1] for u in after if u[1] in projected]:
        raise ValueError("the batch puts blocks in a different order")
    if not different and not any(e.get("tweaked") for e in events):
        return
    if not different or not all(
        any(e.get("tweaked") and e["target"] == key for e in events) for key in different
    ):
        raise ValueError("the batch does not give the proposed result")
    # A tweak can change the proposed result, but it still has to affect the
    # same targets, leave them in the same places, and keep the same action.
    for key in different:
        if key not in projected or key not in actual or projected[key][0] != actual[key][0]:
            raise ValueError("a tweak changes the operation")
    _check_tweak(before, after, change, different)
