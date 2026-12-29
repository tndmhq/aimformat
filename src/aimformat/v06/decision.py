"""Apply a retained proposal to the state just before its decision."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar

from .address import Place, locate_text, resolve_address
from .content import cached_grids, changed_grids, grid, rows_of, text_of, wrap
from .places import Places
from .registry import MARKS, PARAGRAPHS
from .styles import Rule, Styles, join_declarations
from .tables import delete_axis, merge, structure
from .tree import Document, Node, block_lines, clone, inline, parse

Unit = tuple[str, str, str]


def _state_document(state: list[Unit]) -> Document:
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


class ParsedState:
    """One parse per changed history unit, bounded to the current units."""

    def __init__(self) -> None:
        self.units: dict[tuple[str, str], tuple[str, Node]] = {}

    def document(self, state: list[Unit], *, partial: bool = False) -> Document:
        doc = _state_document([u for u in state if not u[0]])
        holders = {"main": doc.main}
        live = set()
        for part, key, text in state:
            if not part:
                continue
            name = (part, key)
            live.add(name)
            cached = self.units.get(name)
            if cached is None or cached[0] != text:
                root = parse(text)[0]
                if len(root.elements()) != 1:
                    raise ValueError(f"{key} must contain one history unit")
                cached = text, root.elements()[0]
                self.units[name] = cached
            node = clone(cached[1])
            if part == "datalist":
                holder = doc.body
            else:
                found_holder = holders.get(part)
                if found_holder is None:
                    holder = Node(
                        "section" if part == "page-parts" else part,
                        {"id": "page-parts"} if part == "page-parts" else {},
                    )
                    holder.up = doc.body
                    doc.body.kids.append(holder)
                    holders[part] = holder
                else:
                    holder = found_holder
            node.up = holder
            holder.kids.append(node)
        if not partial:
            for name in self.units.keys() - live:
                del self.units[name]
        return doc


_STATE_CACHE: ContextVar[ParsedState | None] = ContextVar("aim_state_cache", default=None)


@contextmanager
def parsed_states() -> Iterator[None]:
    token = _STATE_CACHE.set(ParsedState())
    try:
        yield
    finally:
        _STATE_CACHE.reset(token)


def state_document(state: list[Unit], *, partial: bool = False) -> Document:
    cache = _STATE_CACHE.get()
    return cache.document(state, partial=partial) if cache is not None else _state_document(state)


def rebase(change: Node, base: Node) -> Node:
    """Translate addresses in an added table fragment to its accepted grid."""
    import re

    result = clone(change)
    if base.get("kind") != "add":
        return result
    prefix = base.get("id")
    inside, after = base.get("in"), base.get("after")
    payload = base.elements()
    if not inside:
        table = next((n for n in payload if n.tag == "table"), None)
        if table is None:
            return result
        inside = table.get("id")
    for attr in ("in", "of", "to", "after"):
        value = result.get(attr)
        if value != prefix and not value.startswith(prefix + " "):
            continue
        suffix = value[len(prefix) :]
        if " r" in inside:
            suffix = re.sub(r" r1(?= |$)", "", suffix)
        if after.startswith("r") and after[1:].isdigit():
            suffix = re.sub(r" r(\d+)", lambda m: f" r{int(m[1]) + int(after[1:])}", suffix)
        elif after.startswith("c") and after[1:].isdigit():
            suffix = re.sub(r" c(\d+)", lambda m: f" c{int(m[1]) + int(after[1:])}", suffix)
        result.attrs[attr] = inside + suffix
    return result


def project_bases(
    state: list[Unit], change: Node, pending: dict[str, Node]
) -> tuple[list[Unit], Node]:
    """Project an ancestor chain and translate its proposal-only addresses."""
    chain: list[Node] = []
    seen: set[str] = set()
    name = change.get("base")
    while name:
        if name in seen or len(chain) >= 100:
            raise ValueError("proposal bases must be acyclic and at most 100 deep")
        if name not in pending:
            raise ValueError(f"{name} is not pending; choose a current base")
        seen.add(name)
        parent = pending[name]
        chain.append(parent)
        name = parent.get("base")
    for index in range(len(chain) - 1, -1, -1):
        parent = chain[index]
        for ancestor in chain[index + 1 :]:
            parent = rebase(parent, ancestor)
        state = expected_state(state, parent)
    effective = change
    for parent in chain:
        effective = rebase(effective, parent)
    return state, effective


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
            existing = rows_of(holder)
            boundary = existing.index(anchor) + 1 if anchor is not None else 0
            if any(
                y <= boundary < y + cell.number("rowspan") - 1
                for (y, _), cell in grid(holder)[0].items()
            ):
                raise ValueError(
                    "choose a row boundary outside merged cells before adding full rows"
                )
            parent = (
                anchor.up if anchor is not None else existing[0].up if existing else holder
            ) or holder
            if anchor is None and parent is holder:
                anchor = next((n for n in holder.elements() if n.tag == "colgroup"), None)
            _insert(parent, anchor, rows)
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
    places, _, width = grid(table)
    existing_rows = rows_of(table)
    if len(rows) != len(existing_rows) or column > width:
        raise ValueError("supply one payload row per table row and an existing column boundary")
    amount = max((sum(c.number("colspan") for c in row.elements()) for row in rows), default=0)
    if not amount:
        raise ValueError("the column payload needs at least one new cell")
    crossing = {
        (y, x): c for (y, x), c in places.items() if x <= column < x + c.number("colspan") - 1
    }
    anchors: dict[int, Node] = {}
    for (y, x), cell in places.items():
        if x <= column:
            anchors[y] = cell
    through_rows = {
        row: cell
        for (top, _), cell in crossing.items()
        for row in range(top, top + cell.number("rowspan"))
    }
    for y, (row, added) in enumerate(zip(existing_rows, rows, strict=True), 1):
        through = through_rows.get(y)
        if through is not None:
            if added.elements():
                raise ValueError(
                    "leave the payload row empty where the added column crosses a merged cell"
                )
            continue
        if not added.elements():
            # A rowspan in the payload itself may occupy this row.
            continue
        anchor = anchors.get(y)
        _insert(row, anchor, added.elements())
    for cell in crossing.values():
        cell.attrs["colspan"] = str(cell.number("colspan") + amount)
        values = dict(cell.style)
        values.pop("width", None)
        if values:
            cell.attrs["style"] = join_declarations(list(values.items()))
        else:
            cell.attrs.pop("style", None)
    group = next((child for child in table.elements() if child.tag == "colgroup"), None)
    if group is not None:
        declared = group.elements()
        new = []
        first_cells = rows[0].elements()
        for index in range(amount):
            width_value = first_cells[index].look.get("width") if index < len(first_cells) else None
            attrs: dict[str, str | None] = (
                {"style": "width:" + width_value}
                if width_value
                else declared[max(0, column - 1)].attrs.copy()
            )
            new.append(Node("col", attrs))
        _insert(group, declared[column - 1] if column else None, new)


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


def _join(doc: Document, block: Node, nodes: tuple[Node, ...]) -> dict[Node, Node]:
    if block.up is None:
        raise ValueError("join has no flow")
    if block.tag == "td":
        return merge(doc, block, nodes[-1])
    siblings = block.up.elements()
    second = next((n for n in siblings[siblings.index(block) + 1 :] if not _anchored(n)), None)
    if second is None or second.tag not in PARAGRAPHS:
        raise ValueError("join has no next paragraph")
    block.tag, block.attrs = second.tag, {**second.attrs, "id": block.get("id")}
    block.kids.extend(second.kids)
    _drop(second)
    for node in doc.html.walk():
        for attr in ("href", "data-to"):
            old = "#" + second.get("id") if attr == "href" else second.get("id")
            if old and node.get(attr) == old:
                node.attrs[attr] = ("#" if attr == "href" else "") + block.get("id")
    _marks(block)
    return {}


def expected_state(state: list[Unit], change: Node) -> list[Unit]:
    """Project the proposal, without using any asserted event after-values."""
    # Word edits cannot reorder unrelated units. Keep their exact strings rather
    # than serializing them again for each decision in a long history.
    name = change.get("in").split(" ")[0]
    local = next((u for u in state if u[1] == name and u[0]), None)
    if (
        local is not None
        and not any(u[0] in ("aim-comments", "aim-ranges") for u in state)
        and change.get("kind") in ("", "format")
        and not any(n.tag == "aside" for n in change.walk())
    ):
        subset = [
            u for u in state if not u[0] or u is local or u[0] in ("aim-comments", "aim-ranges")
        ]
        doc = state_document(subset, partial=True)
        if not any(
            n.tag == "aside" or n.tag == "a" and n.classes[:1] in (["fn"], ["en"])
            for n in doc.main.walk()
        ):
            apply(doc, change)
            changed = {key: (part, key, text) for part, key, text in doc.units()}
            return [
                changed.get(key, unit)
                if key == name or unit[0] in ("aim-comments", "aim-ranges")
                else unit
                for unit in state
                for key in [unit[1]]
            ]
    doc = state_document(state)
    apply(doc, change)
    result = doc.units()
    result.extend(u for u in state if u[1] == "aim:source")
    return result


def _delete_section(doc: Document, section: Node) -> None:
    """The setup after a removed section break becomes the preceding setup."""
    sections = [n for n in doc.main.elements() if n.tag == "hr"]
    index = sections.index(section)
    name = section.classes[1] if len(section.classes) > 1 else ""
    if index:
        previous = sections[index - 1]
        previous.attrs["class"] = "section" + (" " + name if name else "")
        previous.attrs["style"] = section.get("style")
    elif name:
        styles = doc.styles
        default = styles.named("page").get("")
        old = dict(default.decls) if default is not None else {}
        selected = styles.named("page")[name]
        inherited = {k: v for k, v in old.items() if k != "--page-start"}
        for rule in styles.rules:
            if rule.kind == "page" and rule.name:
                rule.decls = list({**inherited, **dict(rule.decls)}.items())
        replacement = Rule(
            "@page", join_declarations(list({**old, **dict(selected.decls)}.items())), 0
        )
        if default is not None:
            styles.rules[styles.rules.index(default)] = replacement
        else:
            styles.rules.insert(
                1 if styles.rules and styles.rules[0].head == "main" else 0, replacement
            )
        assert doc.style_node is not None
        doc.style_node.raw = styles.text()
        doc.__dict__.pop("styles", None)
    _drop(section)


def apply(doc: Document, change: Node) -> None:
    """Carry out one operation. Both editing and the checker call this kernel."""
    with cached_grids():
        _apply(doc, change)


def _apply(doc: Document, change: Node) -> None:
    kind, what = change.get("kind"), change.get("of")
    if kind not in (
        "",
        "add",
        "delete",
        "move",
        "join",
        "split",
        "format",
        "property",
        "part",
        "style-rule",
    ):
        raise ValueError("choose add, delete, move, join, split, format or a change of words")
    if kind in ("delete", "move", "join") and not what:
        raise ValueError(f"{kind} needs an of address; name the whole block, row, column or cell")
    if kind in ("", "split") and not change.get("in"):
        raise ValueError("name the text block with an in address")
    places = (
        Places(doc)
        if kind != "part" and (doc.entries("aim-comments") or doc.entries("aim-ranges"))
        else None
    )
    if kind == "style-rule":
        selector = change.get("name")
        styles = doc.styles
        new_rules = []
        for rule in styles.rules:
            if selector in rule.selectors:
                rule.selectors = [s for s in rule.selectors if s != selector]
                if rule.selectors:
                    new_rules.append(rule)
            elif rule.head != selector:
                new_rules.append(rule)
        if "value" in change.attrs:
            added = Styles(selector + "{" + change.get("value") + "}\n")
            if added.rest or len(added.rules) != 1 or added.rules[0].head != selector:
                raise ValueError("supply one style selector and its declarations")
            new_rules.extend(added.rules)

        def rank(rule: Rule) -> int:
            if rule.kind == "page":
                return 2 if rule.name else 1
            if rule.kind in ("list", "table"):
                return 3 if rule.kind == "list" else 9
            if rule.head == "main":
                return 0
            if "--look" in rule.good:
                return 7
            if "--on" in rule.good:
                return 6
            return 5 if rule.head.startswith(".") else 4

        assert doc.style_node is not None
        doc.style_node.raw = "\n".join(r.text() for r in sorted(new_rules, key=rank)) + "\n"
        doc.__dict__.pop("styles", None)
    elif kind == "property":
        name = change.get("name")
        if name not in (
            "title",
            "author",
            "subject",
            "keywords",
            "description",
        ) and not name.startswith("property:"):
            raise ValueError("choose a document property, or use the property: prefix")
        if name == "title":
            title = next(n for n in doc.head.elements() if n.tag == "title")
            title.kids = [change.get("value")]
        else:
            target = next(
                (n for n in doc.head.elements() if n.tag == "meta" and n.get("name") == name), None
            )
            if target is not None:
                doc.head.kids.remove(target)
            if "value" in change.attrs:
                node = Node("meta", {"name": name, "content": change.get("value")})
                node.up = doc.head
                doc.head.kids.append(node)
    elif kind == "part":
        tag = change.get("part")
        if tag not in ("aim-comments", "aim-ranges", "section", "datalist"):
            raise ValueError("choose comments, ranges, page parts or an option list")
        holder = doc.body if tag == "datalist" else doc.part(tag)
        if holder is None:
            holder = Node(tag, {"id": "page-parts"} if tag == "section" else {})
            holder.up = doc.body
            doc.body.kids.append(holder)
        target = doc.ids.get(what)
        if what and target is None:
            raise ValueError(f"{what} is missing; read the part before replacing it")
        if target is not None:
            if target.up is not holder:
                raise ValueError("target is in another part; read its address again")
            index = holder.kids.index(target)
            holder.kids[index : index + 1] = [clone(k) for k in change.elements()]
            if tag == "aim-comments" and not change.elements():
                holder.kids = [
                    k for k in holder.kids if not isinstance(k, Node) or k.get("re") != what
                ]
        else:
            holder.kids.extend(clone(k) for k in change.elements())
    elif kind == "add":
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
                if places is not None and block.tag in PARAGRAPHS and block.up is not None:
                    siblings = block.up.elements()
                    second = next(
                        (n for n in siblings[siblings.index(block) + 1 :] if not _anchored(n)), None
                    )
                    if second is not None:
                        places.join(block, second, len(text_of(block)))
                mapped = _join(doc, block, members)
                if places is not None and mapped:
                    places.merge(mapped, block)
            elif kind == "delete":
                if (
                    (place.column or place.row)
                    and not place.block
                    and not (place.row and place.column)
                ):
                    table = doc.table(what.split(" ")[0])
                    assert table is not None
                    last = (
                        resolve_address(
                            doc, change.get("to"), whole=True, on=change.attrs.get("end")
                        )
                        if change.get("to")
                        else place
                    )
                    if not isinstance(last, Place):
                        raise ValueError(last.detail)
                    delete_axis(
                        table,
                        place.column or place.row,
                        last.column or last.row,
                        columns=bool(place.column),
                    )
                else:
                    for node in members:
                        if node.tag == "hr":
                            _delete_section(doc, node)
                        else:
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
            cut = _quote(block, change, change.get("on"))[1]
            _split(doc, block, change)
            if places is not None and block.up is not None:
                siblings = block.up.elements()
                places.split(block, siblings[siblings.index(block) + 1], cut)
        else:
            if places is not None:
                places.words(
                    block,
                    [(a, b, sum(map(_width, kids))) for a, b, kids in _word_edits(block, change)],
                )
            _edit_words(doc, block, change)
    changed_grids()
    _order_notes(doc)
    proposal_id = change.get("id")
    if proposal_id:
        payload = change.elements()
        landed = payload[0].get("id") if kind == "add" and payload else change.get("in")
        if landed:
            for entry in doc.entries("aim-comments"):
                address = entry.get("in")
                if address == proposal_id or address.startswith(proposal_id + " "):
                    entry.attrs["in"] = landed + address[len(proposal_id) :]
    if places is not None:
        places.write(doc)
    from .lint import normalize

    normalize(doc)
    # Repair parent links for moved inline content and update the live id index.
    ids = doc.ids
    live: dict[str, Node] = {}
    for node in doc.html.walk():
        if node.get("id"):
            live[node.get("id")] = node
        for child in node.elements():
            child.up = node
    ids.clear()
    ids.update(live)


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
        expected = state_document(expected_state(before, change))
        actual_doc = state_document(after)
        for key in keys:
            left, right = expected.ids.get(key), actual_doc.ids.get(key)
            if left is None or right is None or structure(left) != structure(right):
                raise ValueError(
                    "a table tweak changes its grid or cell blocks; propose a separate operation"
                )
        if change.get("in"):
            address = change.get("in")
            target = address.split(" ")[0]
            left_table, right_table = expected.table(target), actual_doc.table(target)
            if left_table is None or right_table is None:
                raise ValueError("table addition has no target table")
            left_cells, _, _ = grid(left_table)
            right_cells, _, _ = grid(right_table)
            payload = change.elements()[0]
            rows = rows_of(payload)
            after_at = change.get("after")
            offset = int(after_at[1:])
            added_rows = after_at.startswith("r")
            amount = len(rows) if added_rows else grid(payload)[2]
            row_only = int(address.split(" r")[1]) if " r" in address else 0
            for (row, column), cell in left_cells.items():
                selected = offset < (row if added_rows else column) <= offset + amount
                selected &= not row_only or row == row_only
                if not selected and inline([cell]) != inline([right_cells[row, column]]):
                    raise ValueError("a tweak changes a pre-existing cell")
            for row, (left_row, right_row) in enumerate(
                zip(rows_of(left_table), rows_of(right_table), strict=True), 1
            ):
                if (
                    not (added_rows and offset < row <= offset + amount)
                    and left_row.attrs != right_row.attrs
                ):
                    raise ValueError("a tweak changes a pre-existing row")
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
    if actual.keys() != projected.keys() or any(
        actual[key] != projected[key] for key in projected.keys() - changed
    ):
        raise ValueError("the result changes material outside the proposed operation")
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
