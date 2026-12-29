"""Table operations shared by editing and retained-decision validation."""

from __future__ import annotations

from .content import grid, rows_of
from .registry import REG
from .styles import computed_style, join_declarations, side
from .tree import Document, Node, ancestors, holds_blocks, inline


def _span(cell: Node, name: str, value: int) -> None:
    if value == 1:
        cell.attrs.pop(name, None)
    else:
        cell.attrs[name] = str(value)


def _style(node: Node, values: dict[str, str]) -> None:
    if values:
        node.attrs["style"] = join_declarations(list(values.items()))
    else:
        node.attrs.pop("style", None)


def _table(cell: Node) -> Node:
    return next(n for n in ancestors(cell) if n.tag == "table")


def _flow(cell: Node, referenced: set[Node], doc: Document) -> list[Node]:
    if holds_blocks(cell):
        blocks = cell.elements()
    else:
        paragraph = Node("p", {})
        paragraph.kids = cell.kids
        if "dir" in cell.attrs:
            paragraph.attrs["dir"] = cell.attrs["dir"]
        classes = []
        text_properties = set(REG["cell_properties"]["paragraph"] + REG["cell_properties"]["text"])
        for name in cell.classes:
            properties = set(doc.styles.of("." + name)) - {"--look", "--name"}
            if properties & text_properties and properties - text_properties:
                raise ValueError(
                    "split the mixed cell/text look into separate looks before merging"
                )
            if properties <= text_properties:
                classes.append(name)
        if classes:
            paragraph.attrs["class"] = " ".join(classes)
        _style(
            paragraph,
            {
                k: v
                for k, v in cell.style
                if k in REG["cell_properties"]["paragraph"] + REG["cell_properties"]["text"]
            },
        )
        blocks = [paragraph]
    if len(blocks) == 1 and blocks[0].tag == "p" and not blocks[0].kids:
        paragraph = blocks[0]
        if not paragraph.attrs and cell not in referenced:
            return []
    return blocks


def merge(doc: Document, first: Node, last: Node) -> dict[Node, Node]:
    """Merge a closed rectangle of whole cells, preserving its first identity."""
    table = _table(first)
    if _table(last) is not table:
        raise ValueError("choose cells in one table")
    cells, _, _ = grid(table)
    origins = {cell: pos for pos, cell in cells.items()}
    y1, x1 = origins[first]
    y2, x2 = origins[last]
    y2 += last.number("rowspan") - 1
    x2 += last.number("colspan") - 1
    if y2 < y1 or x2 < x1:
        raise ValueError("choose the top-left cell first and bottom-right cell last")
    rows = rows_of(table)
    if any(row.up is not rows[y1 - 1].up for row in rows[y1 - 1 : y2]):
        raise ValueError("merge within one row group; split the selection at the header boundary")
    selected = []
    area = 0
    for (y, x), cell in cells.items():
        bottom, right = y + cell.number("rowspan") - 1, x + cell.number("colspan") - 1
        if y <= y2 and bottom >= y1 and x <= x2 and right >= x1:
            if y < y1 or x < x1 or bottom > y2 or right > x2:
                raise ValueError("selection cuts a merged cell; include the entire cell")
            selected.append(cell)
            area += cell.number("rowspan") * cell.number("colspan")
    if len(selected) < 2 or area != (y2 - y1 + 1) * (x2 - x1 + 1):
        raise ValueError("choose a filled rectangle containing at least two cells")
    referenced: set[Node] = set()
    for node in doc.html.walk():
        for attr in ("href", "in", "of", "to", "after", "data-to"):
            value = node.get(attr)
            target = doc.at(value[1:] if attr == "href" else value) if value else None
            if target is not None:
                referenced.add(target)
    mapped: dict[Node, Node] = {}
    blocks: list[Node] = []
    for cell in selected:
        following = _flow(cell, referenced, doc)
        mapped[cell] = following[0] if following and not holds_blocks(cell) else first
        if blocks and blocks[-1].tag == "table" and following:
            blocks.append(Node("p", {}))
        blocks.extend(following)
    first_look = computed_style(doc.styles, first)
    cell_properties = set(REG["cell_properties"]["cell"])
    paint: dict[str, str] = {}
    cell_classes = []
    for name in first.classes:
        values = doc.styles.of("." + name)
        properties = set(values) - {"--look", "--name"}
        if properties <= cell_properties:
            if "width" in values:
                paint.update({k: v for k, v in values.items() if k in cell_properties})
            else:
                cell_classes.append(name)
    if cell_classes:
        first.attrs["class"] = " ".join(cell_classes)
    else:
        first.attrs.pop("class", None)
    paint.update({k: v for k, v in first.style if k in cell_properties})
    paint.pop("width", None)
    last_look = computed_style(doc.styles, last)
    direction = next((n.get("dir") for n in [table, *ancestors(table)] if n.get("dir")), "ltr")
    for edge in ("border-bottom", "border-left" if direction == "rtl" else "border-right"):
        value = side(last_look, "border", edge.removeprefix("border-")) or "none"
        old = side(first_look, "border", edge.removeprefix("border-")) or "none"
        if value != "none" or old != "none":
            paint[edge] = value
        else:
            paint.pop(edge, None)
    _style(first, paint)
    first.kids = [*blocks]
    if len(blocks) == 1 and blocks[0].tag == "p" and not blocks[0].attrs:
        first.kids = blocks[0].kids
        mapped = {old: first if new is blocks[0] else new for old, new in mapped.items()}
    for child in first.elements():
        child.up = first
    _span(first, "rowspan", y2 - y1 + 1)
    _span(first, "colspan", x2 - x1 + 1)
    removed = {cell.get("id") for cell in selected[1:] if cell.get("id")}
    for cell in selected[1:]:
        assert cell.up is not None
        cell.up.kids.remove(cell)
    for node in doc.html.walk():
        for attr in ("href", "in", "of", "to", "after", "data-to"):
            value = node.get(attr)
            key = value[1:] if attr == "href" else value.split(" ")[0]
            if key in removed:
                if not first.get("id"):
                    raise ValueError("the surviving cell needs an id; give it one before merging")
                node.attrs[attr] = (
                    ("#" if attr == "href" else "")
                    + first.get("id")
                    + (value[len(key) :] if attr != "href" else "")
                )

    return mapped


def delete_axis(table: Node, start: int, stop: int, *, columns: bool) -> None:
    """Delete grid lines while retaining every partially surviving cell."""
    cells, widths, width = grid(table)
    rows = rows_of(table)
    size = width if columns else len(widths)
    if not 1 <= start <= stop <= size or stop - start + 1 == size:
        raise ValueError("leave at least one row and column; delete the table to remove it all")
    rebuilt: dict[int, list[tuple[int, Node]]] = {i: [] for i in range(1, len(rows) + 1)}
    for (y, x), cell in cells.items():
        origin = x if columns else y
        span = cell.number("colspan" if columns else "rowspan")
        overlap = max(0, min(origin + span - 1, stop) - max(origin, start) + 1)
        if overlap == span:
            continue
        if overlap:
            _span(cell, "colspan" if columns else "rowspan", span - overlap)
            if columns:
                _style(cell, {k: v for k, v in cell.style if k != "width"})
        new_y = stop + 1 if not columns and start <= y <= stop else y
        rebuilt[new_y].append((x, cell))
    for y, row in enumerate(rows, 1):
        row.kids = [cell for _, cell in sorted(rebuilt[y], key=lambda item: item[0])]
        for cell in row.elements():
            cell.up = row
        if not columns and start <= y <= stop:
            assert row.up is not None
            row.up.kids.remove(row)
    if columns:
        for row, old_width in zip(rows, widths, strict=True):
            values = dict(row.style)
            for prop, left, right in (
                ("--before", 1, int(values.get("--before", 0))),
                ("--after", old_width - int(values.get("--after", 0)) + 1, old_width),
            ):
                count = int(values.get(prop, 0))
                count -= max(0, min(right, stop) - max(left, start) + 1)
                if count:
                    values[prop] = str(count)
                else:
                    values.pop(prop, None)
            _style(row, values)
        for group in table.elements():
            if group.tag == "colgroup":
                group.kids = [*group.elements()[: start - 1], *group.elements()[stop:]]
    for group in list(table.elements()):
        if group.tag == "thead" and not group.elements():
            table.kids.remove(group)


def structure(node: Node) -> tuple:
    """The recursive table/block shape which an addition tweak must preserve."""
    if node.tag == "table":
        return (
            "table",
            tuple(sorted(node.attrs.items())),
            tuple(structure(k) for k in node.elements()),
        )
    if node.tag in ("thead", "colgroup"):
        return (node.tag, tuple(structure(k) for k in node.elements()))
    if node.tag == "tr":
        return (
            "tr",
            tuple(sorted((k, v) for k, v in node.attrs.items() if k != "style")),
            tuple((k, v) for k, v in node.style if k not in ("height", "--height")),
            tuple(structure(k) for k in node.elements()),
        )
    if node.tag == "col":
        return ("col", inline([node]))
    if node.tag == "td":
        return (
            "td",
            node.get("id"),
            node.number("rowspan"),
            node.number("colspan"),
            tuple((k, v) for k, v in node.style if k == "width"),
            tuple(structure(k) for k in node.elements()) if holds_blocks(node) else ("text",),
        )
    return (
        node.tag,
        node.get("id"),
        tuple(structure(k) for k in node.elements()) if holds_blocks(node) else (),
    )
