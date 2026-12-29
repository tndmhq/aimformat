"""Addressed editing and proposal decisions over the shared operation kernel."""

from __future__ import annotations

import datetime
import json
from collections.abc import Callable, Iterable
from functools import wraps
from typing import Any, TypeVar

from .decision import (
    Unit,
    apply,
    expected_state,
    project_bases,
    rebase,
    state_document,
    verify_decision,
)
from .engine import engine_css
from .history import doc_hash, doc_hash_of, json_line, projection, read_change
from .tree import Broken, Document, Node, clone, copy_document, inline, parse, serialize

T = TypeVar("T")


def atomic(function: Callable[..., T]) -> Callable[..., T]:
    """A refused edit leaves document, lane, history and undo state unchanged."""

    @wraps(function)
    def guarded(self: Edit, *args: Any, **kwargs: Any) -> T:
        if self._transaction:
            return function(self, *args, **kwargs)
        backup = copy_document(self.doc)
        old_state = self._state
        log, undo, redo, taken = (
            self.log.copy(),
            self._undo.copy(),
            self._redo.copy(),
            self._taken.copy(),
        )
        self._transaction = True
        try:
            result = function(self, *args, **kwargs)
            from .lint import Check

            before = {key: text for _, key, text in old_state}
            roots = [
                self.doc.ids[key]
                for _, key, text in self._state
                if key in self.doc.ids and before.get(key) != text
            ]
            roots.extend(self.doc.entries("aim-changes"))
            errors = Check.changed(self.doc, roots).errors()
            if errors:
                code, line, detail = errors[0]
                raise Broken(
                    f"{code} at line {line}: {detail}; read the target and revise the operation"
                )
            return result
        except Exception:
            self.doc, self.log, self._undo, self._redo, self._taken = backup, log, undo, redo, taken
            self._state = old_state
            raise
        finally:
            self._transaction = False

    return guarded


def text_nodes(value: str) -> list[Node | str]:
    """Represent line feeds as inline breaks, preserving the address text."""
    result: list[Node | str] = []
    for index, line in enumerate(value.split("\n")):
        if index:
            result.append(Node("br", {}))
        if line:
            result.append(line)
    return result


def changes(before: list[Unit], after: list[Unit]) -> list[dict]:
    """Express a state difference as reversible unit actions in application order."""
    if len(before) == len(after) and all(
        a[:2] == b[:2] for a, b in zip(before, after, strict=True)
    ):
        return [
            dict(action="modify", target=a[1], before=a[2], after=b[2])
            for a, b in zip(before, after, strict=True)
            if a[2] != b[2]
        ]
    current = {key: (part, text) for part, key, text in before}
    previous = {u[1]: before[i - 1][1] if i else None for i, u in enumerate(before)}
    following = {
        u[1]: before[i + 1][1] if i + 1 < len(before) else None for i, u in enumerate(before)
    }
    head = before[0][1] if before else None
    actions: list[dict] = []

    def detach(key: str) -> None:
        nonlocal head
        left, right = previous[key], following[key]
        if left is not None:
            following[left] = right
        else:
            head = right
        if right is not None:
            previous[right] = left

    def insert(key: str, left: str | None) -> None:
        nonlocal head
        right = following[left] if left is not None else head
        previous[key], following[key] = left, right
        if left is not None:
            following[left] = key
        else:
            head = key
        if right is not None:
            previous[right] = key

    def anchor(key: str) -> dict:
        part = current[key][0]
        left = previous[key]
        return {
            "in": part,
            "after": left if left is not None and current[left][0] == part else None,
        }

    wanted = {key for _, key, _ in after}
    for _, key, text in reversed(before):
        if key not in wanted:
            actions.append(dict(action="delete", target=key, before=text, anchor=anchor(key)))
            detach(key)
            del current[key]
    left = None
    for part, key, text in after:
        destination = {
            "in": part,
            "after": left if left is not None and current[left][0] == part else None,
        }
        if key not in current:
            actions.append(dict(action="add", target=key, after=text, anchor=destination))
            current[key] = part, text
            insert(key, left)
        else:
            old_part, old = current[key]
            if old != text:
                actions.append(dict(action="modify", target=key, before=old, after=text))
            if previous[key] != left or old_part != part:
                actions.append(
                    dict(action="move", target=key, **{"from": anchor(key), "to": destination})
                )
                detach(key)
                insert(key, left)
            current[key] = part, text
        left = key
    return actions


def apply_event(state: list[Unit], event: dict) -> list[Unit]:
    """Apply a recorded action, refusing a stale preimage or anchor."""
    result = state.copy()
    target = event["target"]
    at = next((i for i, u in enumerate(result) if u[1] == target), None)
    action = event["action"]
    if action != "add" and at is None:
        raise Broken(f"{target} is missing; reconcile before replaying this event")
    if action == "modify":
        assert at is not None
        part, _, text = result[at]
        if "line" in event:
            lines, start = text.split("\n"), event["line"] - 1
            old = event["before"].split("\n") if "before" in event else []
            if not 0 <= start <= len(lines) or lines[start : start + len(old)] != old:
                raise Broken(f"{target} lines changed; undo later edits first")
            lines[start : start + len(old)] = event["after"].split("\n") if "after" in event else []
            text = "\n".join(lines)
        else:
            if text != event["before"]:
                raise Broken(f"{target} changed since the event; undo later edits first")
            text = event["after"]
        result[at] = part, target, text
    else:
        if action in ("delete", "move"):
            assert at is not None
            part, _, text = result[at]
            anchor = {
                "in": part,
                "after": result[at - 1][1] if at and result[at - 1][0] == part else None,
            }
            if anchor != event["anchor" if action == "delete" else "from"]:
                raise Broken(f"{target} moved; undo later moves first")
            if action == "delete" and text != event["before"]:
                raise Broken(f"{target} changed; undo later edits first")
            result.pop(at)
        if action in ("add", "move"):
            if action == "add":
                if at is not None:
                    raise Broken(f"{target} already exists; reconcile before replay")
                text = event["after"]
            anchor = event["anchor" if action == "add" else "to"]
            after = anchor["after"]
            if after is not None:
                index = next(
                    (i + 1 for i, u in enumerate(result) if u[:2] == (anchor["in"], after)), None
                )
                if index is None:
                    raise Broken(f"anchor {after} is missing; restore it first")
            else:
                rank = ["", "main", "page-parts", "aim-comments", "aim-ranges", "datalist"]
                index = next(
                    (
                        i
                        for i, u in enumerate(result)
                        if rank.index(u[0]) >= rank.index(anchor["in"])
                    ),
                    len(result),
                )
            result.insert(index, (anchor["in"], target, text))
    return result


def retained_state(log: list[dict], document: Document | None = None) -> list[Unit]:
    """Recover the current projection from a retained snapshot and its actions."""
    import re

    baselines = [i for i, e in enumerate(log) if e["kind"] == "baseline"]
    if not baselines:
        raise Broken("a retained baseline is required; recover the source or make a baseline")
    at = baselines[-1]
    baseline = log[at]
    if "snapshot" in baseline:
        snapshot = "\n".join(baseline["snapshot"])
    else:
        import base64

        from .history import read_source

        source = document.part("script", "application/aim-source") if document else None
        if source is None:
            targets = ", ".join(u[0] for u in baseline.get("units", []))
            raise Broken(f"kept source for {targets} is missing; restore it or make a new baseline")
        snapshot = read_source(base64.b64decode("".join(source.raw.split()), validate=True))[
            "first"
        ]
        snapshot += source.get("data-hash") + "\n"
    source_hash = re.search(r"(?m)^sha256:[0-9a-f]+$", snapshot)
    snapshot = re.sub(r"(?m)^(?:img-[0-9a-f]+ sha256:.*|sha256:[0-9a-f]+)$", "", snapshot)
    html, _, rest = snapshot.partition("\n")
    head, _, body = rest.partition("<main>")
    doc = Document(html + "<head>" + head + "</head><body><main>" + body + "</body></html>")
    state = doc.units()
    if source_hash:
        state.append(("", "aim:source", source_hash[0]))
    if "units" in baseline:
        from .history import sha

        expected = dict(baseline["units"])
        for _, key, text in state:
            if expected.pop(key, None) != sha(text + "\n")[:16]:
                raise Broken(f"kept first version of {key} does not match; restore the source")
        if expected:
            raise Broken(f"kept source lacks {', '.join(expected)}; restore the source")
    if document is not None and doc_hash(state, document.pictures) != baseline["doc_hash"]:
        raise Broken(
            "the retained baseline hash does not match; restore its snapshot or kept source"
        )
    for event in log[at + 1 :]:
        if "action" in event:
            state = apply_event(state, event)
    return state


def _part(doc: Document, tag: str) -> Node:
    existing = doc.part(tag)
    if existing is not None:
        return existing
    node = Node(tag, {})
    node.up = doc.body
    doc.body.kids.append(node)
    return node


class Edit:
    """An editing session. Every accepted operation records reversible events."""

    def __init__(
        self,
        document: Document | str | bytes,
        *,
        by: str,
        at: str | None = None,
        validate: bool = True,
    ):
        import re

        from .history import is_time
        from .registry import REG
        from .tree import loads

        if not re.fullmatch(REG["ids"]["person"][0], by):
            raise Broken(
                "use a two- or three-character person id: "
                "a lower-case letter followed by letters or digits"
            )
        if at is not None and not is_time(at):
            raise Broken(
                "use a real UTC time as YYYY-MM-DDThh:mmZ, adding nonzero seconds when needed"
            )
        self.doc = (
            document if isinstance(document, Document) else loads(document, validate=validate)
        )
        self._transaction = False
        self._state = self.doc.units()
        self.by = by
        self.at = at
        self.log: list[dict] = [
            json.loads(line) for line in self.doc.script("aim-history+jsonl").splitlines()
        ]
        self._undo: list[tuple[list[Unit], list[Unit], str | None]] = []
        self._redo: list[tuple[list[Unit], list[Unit], str | None]] = []
        self._taken = set(self.doc.ids)
        for event in self.log:
            self._reserve(event)
        self._next = 1
        if by in self.doc.ids and self.doc.ids[by].tag != "aim-person":
            raise Broken(f"{by} names another element; choose an unused person id")
        if by not in self.doc.ids:
            person = Node("aim-person", {"id": by, "name": by})
            holder = _part(self.doc, "aim-people")
            holder.kids.append(person)
            person.up = holder
            self.doc.ids[by] = person
        if not self.log:
            self._baseline("begin", self._state)

    def _time(self) -> str:
        if self.at is not None:
            return self.at
        now = datetime.datetime.now(datetime.timezone.utc)
        return now.isoformat(timespec="seconds" if now.second else "minutes").replace("+00:00", "Z")

    def _reserve(self, event: dict) -> None:
        if event.get("target"):
            self._taken.add(event["target"])
        for key in ("before", "after", "proposed"):
            if isinstance(event.get(key), str) and event[key].startswith("<"):
                try:
                    self._taken.update(
                        n.get("id") for n in parse(event[key])[0].walk() if n.get("id")
                    )
                except Broken:
                    pass  # A line-level event need not be a complete element.

    def _events(self, actions: list[dict], **fields: object) -> None:
        batch = f"b{len(self.log) + 1}"
        for action in actions:
            details = {**fields, **action}
            if details.get("kind") == "direct_edit":
                for key in ("decision", "change", "tweaked"):
                    details.pop(key, None)
            self.log.append(
                dict(
                    seq=len(self.log) + 1,
                    t=self._time(),
                    by=self.by,
                    batch=batch,
                    **details,
                )
            )
            self._reserve(self.log[-1])

    def baseline(self, label: str = "baseline") -> None:
        self._baseline(label, self.doc.units())

    def _baseline(self, label: str, state: list[Unit]) -> None:
        self._state = state
        snapshot = projection(state, self.doc.pictures)
        self.log = [
            dict(
                kind="baseline",
                label=label,
                seq=1,
                t=self._time(),
                doc_hash=doc_hash_of(snapshot),
                snapshot=snapshot.rstrip("\n").split("\n"),
            )
        ]
        self._undo.clear()
        self._redo.clear()

    def checkpoint(self, label: str) -> None:
        self.log.append(
            dict(
                kind="checkpoint",
                seq=len(self.log) + 1,
                t=self._time(),
                label=label,
                doc_hash=doc_hash(self.doc.units(), self.doc.pictures),
                changes_hash=self.doc.changes_hash(),
            )
        )

    def _install(self, state: list[Unit]) -> None:
        """Replace changed units while preserving live nodes and the id dictionary."""
        old = {key: (part, text) for part, key, text in self._state}
        new = {key: (part, text) for part, key, text in state}
        ids = self.doc.ids
        holder: Node | None

        def forget(node: Node) -> None:
            for child in node.walk():
                if child.get("id") and ids.get(child.get("id")) is child:
                    ids.pop(child.get("id"))

        def remember(node: Node) -> None:
            for child in node.walk():
                if child.get("id"):
                    ids[child.get("id")] = child
                for grandchild in child.elements():
                    grandchild.up = child

        for key in old.keys() - new.keys():
            node = ids.get(key)
            if node is not None and node.up is not None:
                forget(node)
                node.up.kids.remove(node)
        for part, key, text in state:
            if old.get(key) == (part, text):
                continue
            if key == "aim:styles":
                assert self.doc.style_node is not None
                self.doc.style_node.raw = text
                self.doc.__dict__.pop("styles", None)
            elif key == "aim:html":
                self.doc.html.attrs = parse(text + "</html>")[0].elements()[0].attrs
            elif key == "aim:head":
                keep = [
                    n
                    for n in self.doc.head.elements()
                    if n.tag == "style"
                    or n.tag == "meta"
                    and (
                        "charset" in n.attrs
                        or "http-equiv" in n.attrs
                        or n.get("name") == "aim-note"
                    )
                ]
                from .tree import head_rank

                head_nodes = [*keep, *parse(text)[0].elements()]
                head_nodes.sort(key=head_rank)
                self.doc.head.kids = [*head_nodes]
                for n in self.doc.head.elements():
                    n.up = self.doc.head
            elif part:
                node = parse(text)[0].elements()[0]
                previous = ids.get(key)
                if previous is not None and previous.up is not None:
                    holder = previous.up
                    at = holder.kids.index(previous)
                    forget(previous)
                    holder.kids[at] = node
                else:
                    if part == "datalist":
                        holder = self.doc.body
                    elif part == "page-parts":
                        holder = self.doc.part("section", "page-parts")
                        if holder is None:
                            holder = Node("section", {"id": "page-parts"})
                            holder.up = self.doc.body
                            self.doc.body.kids.append(holder)
                    else:
                        holder = _part(self.doc, part)
                    holder.kids.append(node)
                node.up = holder
                remember(node)
        for part in ("main", "page-parts", "aim-comments", "aim-ranges"):
            holder = (
                self.doc.part("section", "page-parts")
                if part == "page-parts"
                else self.doc.part(part)
            )
            if holder is not None:
                holder.kids = [ids[key] for p, key, _ in state if p == part]
                for node in holder.elements():
                    node.up = holder

        self._state = state

    def _name_blocks(self, operation: Node) -> None:
        import secrets
        import string

        if operation.get("kind") not in ("add", "split"):
            return
        inside = self.doc.at(operation.get("in"))
        if inside is not None and inside.tag == "aim-change":
            inside = self.doc.table(operation.get("in")) or inside
        if operation.get("kind") == "add" and inside is not None and inside.tag in ("table", "tr"):
            return
        blocks = operation.elements()
        if operation.get("kind") == "split":
            blocks = blocks[-1:]
        reserved = self._taken | {n.get("id") for n in operation.walk() if n.get("id")}
        for node in blocks:
            if node.get("id"):
                continue
            length = 4
            while 26 * 36 ** (length - 1) <= len(reserved):
                length += 1
            while True:
                name = secrets.choice(string.ascii_lowercase) + "".join(
                    secrets.choice(string.ascii_lowercase + string.digits)
                    for _ in range(length - 1)
                )
                if name not in reserved:
                    break
            node.attrs["id"] = name
            reserved.add(name)

    @atomic
    def run(self, change: Node | str, *, propose: bool = False) -> str | None:
        operation = read_change(change) if isinstance(change, str) else clone(change)
        self._name_blocks(operation)
        if propose:
            return self.propose(operation)
        if operation.get("kind") in ("add", "split"):
            for child in operation.elements():
                for node in child.walk():
                    if node.get("id") in self._taken:
                        raise Broken(
                            f"{node.get('id')} was already used; give the new block a fresh id"
                        )
        before = self._state
        try:
            after = expected_state(before, operation)
        except ValueError as exc:
            address = operation.get("in") or operation.get("of")
            current = self.doc.at(address)
            raise Broken(
                f"{exc}; read {address!r} again and choose its current words: "
                f"{inline([current]) if current else 'missing'}"
            ) from exc
        actions = changes(before, after)
        if not actions:
            raise Broken("the operation changes nothing; choose different content or formatting")
        previous_ids = set(self.doc.ids)
        self._install(after)
        reused = (self.doc.ids.keys() - previous_ids) & self._taken
        if reused:
            raise Broken(f"{', '.join(sorted(reused))} was already used; choose fresh ids")
        self._follow_lane(operation, before)
        self._follow_after(before, after)
        self._taken.update(self.doc.ids)
        if operation.get("kind") != "part":
            for action in actions:
                if action["target"].startswith(("m-", "r-")):
                    action["origin"] = "follow"
        self._events(actions, kind="direct_edit")
        self._undo.append((before, after, None))
        self._redo.clear()
        return None

    def set_style(
        self, selector: str, declarations: str | None, *, propose: bool = False
    ) -> str | None:
        if (
            propose
            and declarations is not None
            and self.doc.styles.target_carrier(selector) is not None
        ):
            return self.format(selector, style=declarations, propose=True)
        attrs: dict[str, str | None] = {"kind": "style-rule", "name": selector}
        if declarations is not None:
            attrs["value"] = declarations
        return self.run(Node("aim-change", attrs), propose=propose)

    def format_words(
        self, address: str, words: str, markup: str, *, propose: bool = False
    ) -> str | None:
        from .content import text_of, wrap

        node = Node("aim-change", {"kind": "format", "in": address})
        node.kids = parse(markup)[0].kids
        if "".join(text_of(wrap(k)) for k in node.kids) != words:
            raise Broken(
                "formatting must retain the quoted characters; use replace for changed words"
            )
        return self.run(node, propose=propose)

    def replace_markup(
        self, address: str, words: str, markup: str, *, propose: bool = False
    ) -> str | None:
        node = Node("aim-change", {"in": address})
        deleted, inserted = Node("del", {}), Node("ins", {})
        deleted.kids = text_nodes(words)
        inserted.kids = parse(markup)[0].kids
        node.kids = [deleted, inserted]
        return self.run(node, propose=propose)

    def link(self, address: str, words: str, href: str, *, propose: bool = False) -> str | None:
        anchor = Node("a", {"href": href})
        anchor.kids = text_nodes(words)
        return self.replace_markup(address, words, inline([anchor]), propose=propose)

    def note(
        self,
        address: str,
        words: str,
        name: str,
        text: str,
        *,
        kind: str = "fn",
        propose: bool = False,
    ) -> str | None:
        if kind not in ("fn", "en"):
            raise Broken("choose fn for a footnote or en for an endnote")
        node = Node("aim-change", {"in": address})
        insert = Node("ins", {})
        insert.kids = [Node("a", {"class": kind, "href": "#" + name})]
        aside = Node("aside", {"id": name, **({"class": "en"} if kind == "en" else {})})
        aside.kids = text_nodes(text)
        node.kids = [words, insert, aside]
        return self.run(node, propose=propose)

    @atomic
    def picture(
        self, symbol: str, markup: str, *, after: str = "", propose: bool = False
    ) -> str | None:
        from .history import picture_hash

        asset = parse(symbol)[0].elements()
        if (
            len(asset) != 1
            or asset[0].tag != "symbol"
            or not picture_hash(asset[0]).startswith(asset[0].get("id").removeprefix("img-"))
        ):
            raise Broken("supply one symbol whose img- id matches its picture hash")
        name = asset[0].get("id")
        old = self.doc.ids.get(name)
        if old is not None and inline([old]) != inline(asset):
            raise Broken("this picture id names different bytes; lengthen its hash prefix")
        if old is None:
            holder = _part(self.doc, "aim-assets")
            svg = next((n for n in holder.elements() if n.tag == "svg"), None)
            if svg is None:
                svg = Node("svg", {})
                svg.up = holder
                holder.kids.append(svg)
            asset[0].up = svg
            svg.kids.append(asset[0])
            self.doc.ids[name] = asset[0]
        try:
            return self.add(markup, after=after, propose=propose)
        except ValueError:
            if old is None:
                self._remove(asset[0])
            raise

    def set_property(self, name: str, value: str | None, *, propose: bool = False) -> str | None:
        if name not in (
            "title",
            "author",
            "subject",
            "keywords",
            "description",
        ) and not name.startswith("property:"):
            raise Broken("use a standard document property or prefix its name with property:")
        attrs: dict[str, str | None] = {"kind": "property", "name": name}
        if value is not None:
            attrs["value"] = value
        return self.run(Node("aim-change", attrs), propose=propose)

    def write_part(
        self, part: str, markup: str, *, replace: str = "", propose: bool = False
    ) -> str | None:
        node = Node("aim-change", {"kind": "part", "part": part, "of": replace})
        node.kids = [*parse(markup)[0].elements()]
        return self.run(node, propose=propose)

    def comment(self, markup: str, *, replace: str = "", propose: bool = False) -> str | None:
        return self.write_part("aim-comments", markup, replace=replace, propose=propose)

    def bookmark(self, markup: str, *, replace: str = "", propose: bool = False) -> str | None:
        return self.write_part("aim-ranges", markup, replace=replace, propose=propose)

    @atomic
    def header(self, markup: str, *, replace: str = "", page: str = "@page") -> None:
        self._page_part("header", markup, replace, page)

    @atomic
    def footer(self, markup: str, *, replace: str = "", page: str = "@page") -> None:
        self._page_part("footer", markup, replace, page)

    def _page_part(self, kind: str, markup: str, replace: str, page: str) -> None:
        nodes = parse(markup)[0].elements()
        if len(nodes) != 1 or nodes[0].tag != kind or not nodes[0].get("id"):
            raise Broken(f"supply one {kind} with an id and its paragraph flow")
        before, events, choices = self._state, len(self.log), len(self._undo)
        self.write_part("section", markup, replace=replace)
        rule = next((r for r in self.doc.styles.rules if r.head == page), None)
        values = dict(rule.decls) if rule is not None else {}
        values["--" + kind] = nodes[0].get("id")
        from .styles import join_declarations

        self.set_style(page, join_declarations(list(values.items())))
        batch = self.log[events]["batch"]
        for event in self.log[events:]:
            event["batch"] = batch
        self._undo[choices:] = [(before, self._state, None)]

    def add(
        self, markup: str, *, after: str = "", inside: str = "", on: str = "", propose: bool = False
    ) -> str | None:
        node = Node("aim-change", {"kind": "add"})
        node.attrs.update({k: v for k, v in (("after", after), ("in", inside), ("on", on)) if v})
        node.kids = [*parse(markup)[0].elements()]
        return self.run(node, propose=propose)

    def insert(
        self,
        address: str,
        text: str,
        *,
        before: str = "",
        after: str = "",
        pos: int | None = None,
        nth: str = "",
        propose: bool = False,
    ) -> str | None:
        """Insert text beside a guarded quote, or at an explicit code-point position."""
        if sum((bool(before), bool(after), pos is not None)) != 1:
            raise Broken("choose exactly one of before, after or pos for the insertion")
        node = Node("aim-change", {"in": address})
        if nth:
            node.attrs["n"] = nth
        if pos is not None:
            node.attrs["pos"] = str(pos)
        added = Node("ins", {})
        added.kids = text_nodes(text)
        node.kids = [*text_nodes(after), added, *text_nodes(before)]
        return self.run(node, propose=propose)

    def replace(
        self, address: str, words: str, replacement: str, *, propose: bool = False, nth: str = ""
    ) -> str | None:
        node = Node("aim-change", {"in": address})
        if nth:
            node.attrs["n"] = nth
        gone, new = Node("del", {}), Node("ins", {})
        gone.kids, new.kids = text_nodes(words), text_nodes(replacement)
        node.kids = [gone, new]
        return self.run(node, propose=propose)

    def delete(
        self,
        address: str,
        *,
        to: str = "",
        on: str | None = None,
        end: str | None = None,
        propose: bool = False,
    ) -> str | None:
        return self._whole("delete", address, propose=propose, to=to, on=on, end=end)

    def move(
        self,
        address: str,
        *,
        after: str,
        to: str = "",
        on: str | None = None,
        end: str | None = None,
        propose: bool = False,
    ) -> str | None:
        return self._whole("move", address, propose=propose, after=after, to=to, on=on, end=end)

    def join(
        self,
        address: str,
        *,
        to: str = "",
        on: str | None = None,
        end: str | None = None,
        propose: bool = False,
    ) -> str | None:
        return self._whole("join", address, propose=propose, to=to, on=on, end=end)

    def format(
        self,
        address: str,
        *,
        style: str = "",
        as_: str = "",
        classes: str = "",
        on: str | None = None,
        propose: bool = False,
    ) -> str | None:
        if not as_:
            node = self.doc.at(address)
            if node is not None and node.tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6", "table"):
                named = [c for c in node.classes if self.doc.styles.sort_of("." + c) != "look"]
                as_ = named[0] if named else ("none" if node.tag == "table" else node.tag)
        return self._whole(
            "format",
            address,
            propose=propose,
            style=style,
            **{"as": as_, "class": classes, "on": on},
        )

    def _whole(self, kind: str, address: str, *, propose: bool, **attrs: str | None) -> str | None:
        node = Node("aim-change", {"kind": kind, "of": address})
        node.attrs.update(
            {k: v for k, v in attrs.items() if v is not None and (v or k in ("on", "end"))}
        )
        return self.run(node, propose=propose)

    def split(self, address: str, words: str, second: str, *, propose: bool = False) -> str | None:
        node = Node("aim-change", {"kind": "split", "in": address, "on": words})
        node.kids = [*parse(second)[0].elements()]
        return self.run(node, propose=propose)

    @atomic
    def propose(self, change: Node | str) -> str:
        node = read_change(change) if isinstance(change, str) else clone(change)
        self._name_blocks(node)
        if node.get("kind") in ("property", "part", "style-rule"):
            raise Broken("the format has no proposal form for this part; use a direct edit")
        if node.get("kind") in ("add", "split"):
            for child in node.elements():
                for item in child.walk():
                    if item.get("id") in self._taken:
                        raise Broken(
                            f"{item.get('id')} was already used; give the new block a fresh id"
                        )
        while f"c-{self._next}" in self._taken:
            self._next += 1
        name = node.get("id") or f"c-{self._next}"
        if name in self._taken:
            raise Broken(f"{name} was already used; omit id to allocate a new one")
        node.attrs.update(id=name, by=node.get("by") or self.by, at=node.get("at") or self._time())
        state, effective = project_bases(
            self.doc.units(), node, {n.get("id"): n for n in self.doc.entries("aim-changes")}
        )
        expected_state(state, effective)
        from .lint import normalize

        temporary = state_document([])
        lane = _part(temporary, "aim-changes")
        lane.kids = [node]
        node.up = lane
        normalize(temporary)
        holder = _part(self.doc, "aim-changes")
        holder.kids.append(node)
        node.up = holder
        self.doc.ids[name] = node
        self._taken.update(n.get("id") for n in node.walk() if n.get("id"))
        return name

    def _pending(self, name: str) -> Node:
        node = next((n for n in self.doc.entries("aim-changes") if n.get("id") == name), None)
        if node is None:
            raise Broken(f"{name} is not pending; read the pending changes and choose one of them")
        return node

    def _remove(self, node: Node) -> None:
        assert node.up is not None
        node.up.kids.remove(node)
        self.doc.ids.pop(node.get("id"), None)

    def select(self, *, group: str | None = None, author: str | None = None) -> list[str]:
        return [
            n.get("id")
            for n in self.doc.entries("aim-changes")
            if (group is None or n.get("group") == group)
            and (author is None or n.get("by") == author)
        ]

    def _follow_lane(self, operation: Node, before: list[Unit]) -> None:
        from .decision import _anchored, _quote
        from .history import words_of

        kind = operation.get("kind")
        if kind not in ("split", "join"):
            return
        old_doc = state_document(before)
        address = operation.get("in") or operation.get("of")
        first = old_doc.at(address)
        if (
            first is None
            or first.up is None
            or first.tag not in ("p", "h1", "h2", "h3", "h4", "h5", "h6")
        ):
            return
        if kind == "join":
            siblings = first.up.elements()
            second = next(
                (n for n in siblings[siblings.index(first) + 1 :] if not _anchored(n)), None
            )
            if second is None:
                return
            old, new = second.get("id"), first.get("id")
            for pending in self.doc.entries("aim-changes"):
                for attr in ("in", "of", "to", "after"):
                    if pending.get(attr) == old:
                        pending.attrs[attr] = new
        else:
            cut = _quote(first, operation, operation.get("on"))[1]
            target = operation.elements()[-1].get("id")
            for pending in self.doc.entries("aim-changes"):
                if pending.get("in") != address or pending.get("base"):
                    continue
                quote = words_of(pending)[0]
                if quote and _quote(first, pending, quote)[0] >= cut:
                    pending.attrs["in"] = target

    def _follow_after(self, before: list[Unit], after: list[Unit]) -> None:
        alive = {key for _, key, _ in after}
        predecessors: dict[str, str] = {}
        last: dict[str, str] = {}
        for part, key, _ in before:
            predecessors[key] = last.get(part, "")
            if key in alive:
                last[part] = key
        for pending in self.doc.entries("aim-changes"):
            anchor = pending.get("after")
            if anchor in predecessors and anchor not in alive:
                replacement = predecessors[anchor]
                if replacement:
                    pending.attrs["after"] = replacement
                else:
                    pending.attrs.pop("after", None)

    @atomic
    def accept(
        self,
        names: str | Iterable[str] | None = None,
        *,
        group: str | None = None,
        author: str | None = None,
        tweak: str | Node | None = None,
    ) -> None:
        selected = self.select(group=group, author=author) if names is None else names
        for name in [selected] if isinstance(selected, str) else selected:
            node = self._pending(name)
            if node.get("base"):
                self._accept_into_base(node)
                continue
            before = self.doc.units()
            effective = read_change(tweak) if isinstance(tweak, str) else tweak or node
            after = expected_state(before, effective)
            actions = changes(before, after)
            if tweak is not None:
                expected = {key: text for _, key, text in expected_state(before, node)}
                for action in actions:
                    if action.get("after") != expected.get(action["target"]):
                        action["tweaked"] = True
            verify_decision(before, after, node, actions)
            if not actions:
                raise Broken("this proposal changes nothing; reject it or revise it")
            actions[0]["proposed"] = inline([node])
            self._install(after)
            self._follow_lane(node, before)
            if node.get("kind") == "add" and not node.get("in"):
                payload = node.elements()
                last = payload[-1].get("id") if payload else ""
                lane = self.doc.entries("aim-changes")
                for later in lane[lane.index(node) + 1 :]:
                    if (
                        last
                        and later.get("kind") == "add"
                        and later.get("in") == node.get("in")
                        and later.get("after") == node.get("after")
                    ):
                        later.attrs["after"] = last
            self._remove(node)
            self._follow_after(before, after)
            for action in actions:
                if action["target"].startswith(("m-", "r-")):
                    action.update(kind="direct_edit", origin="follow")
            self._events(actions, kind="resolution", decision="accepted", change=name)
            for child in self.doc.entries("aim-changes"):
                if child.get("base") == name:
                    updated = rebase(child, node)
                    child.attrs = updated.attrs
                    child.attrs.pop("base")
            self._undo.append((before, after, name))
            self._redo.clear()

    def _accept_into_base(self, node: Node) -> None:
        from .content import text_of
        from .decision import _quote, _slice
        from .history import words_of

        base = self._pending(node.get("base"))
        before = inline([base])
        accepted = self.doc.units()
        pending = {n.get("id"): n for n in self.doc.entries("aim-changes")}
        state, effective_base = project_bases(accepted, base, pending)
        projected, effective_child = project_bases(accepted, node, pending)
        changed_state = expected_state(projected, effective_child)
        changed = state_document(changed_state)
        replacement = clone(base)
        if base.get("kind") == "add":
            virtual = state_document(state)
            lane = _part(virtual, "aim-changes")
            replacement.up = lane
            lane.kids = [replacement]
            virtual.__dict__.pop("ids", None)
            apply(virtual, node)
        elif not base.get("kind") and node.get("kind") in ("", "format"):
            original = state_document(state).at(effective_base.get("in"))
            latest = changed.at(effective_base.get("in"))
            if original is None or latest is None:
                raise Broken(
                    "the base target is missing; read the proposal and choose its target again"
                )
            old, new = words_of(base)
            left, right = _quote(original, effective_base, old)
            length = len(text_of(latest)) - (len(text_of(original)) - len(old))
            deleted, inserted = Node("del", {}), Node("ins", {})
            deleted.kids = text_nodes(old)
            inserted.kids = _slice(
                latest.kids, left, left + length, include_end=right == len(text_of(original))
            )
            replacement.kids = [deleted, inserted]
        else:
            raise Broken(
                "this dependent operation needs a representable base payload; revise its base"
            )
        _, effective_replacement = project_bases(accepted, replacement, pending)
        if expected_state(state, effective_replacement) != changed_state:
            raise Broken(
                "the dependent operation extends outside its base; propose that part separately"
            )
        base.kids = replacement.kids
        for child in base.elements():
            child.up = base
        self._events(
            [dict(proposed=inline([node]), base={"before": before, "after": inline([base])})],
            kind="resolution",
            decision="accepted",
            change=node.get("id"),
        )
        self._remove(node)
        for child in self.doc.entries("aim-changes"):
            if child.get("base") == node.get("id"):
                child.attrs["base"] = base.get("id")
        self._undo.append((accepted, accepted, node.get("id")))
        self._redo.clear()

    @atomic
    def reopen(self, name: str) -> None:
        from .history import _inverse

        active: dict[str, dict] = {}
        for event in self.log:
            if event["kind"] == "resolution":
                if event["decision"] == "reopened":
                    active.pop(event["change"], None)
                elif "proposed" in event:
                    active[event["change"]] = event
        if name not in active:
            raise Broken(f"{name} has no active decision; choose a settled change")
        decision = active[name]
        effects = [
            e
            for e in self.log
            if e.get("batch") == decision["batch"]
            and (e.get("change") == name or e.get("origin") == "follow")
            and "action" in e
        ]
        inverses = [_inverse(e) for e in reversed(effects)]
        state = self.doc.units()
        for event in inverses:
            state = apply_event(state, event)
        previous = self.doc.units()
        self._install(state)
        self._follow_after(previous, state)
        if "base" in decision:
            original = read_change(decision["base"]["before"])
            base = self._pending(original.get("id"))
            if inline([base]) != decision["base"]["after"]:
                raise Broken(
                    "the base changed since this decision; undo later dependent decisions first"
                )
            base.kids = original.kids
            for child in base.elements():
                child.up = base
        restored = read_change(decision["proposed"])
        holder = _part(self.doc, "aim-changes")
        holder.kids.append(restored)
        restored.up = holder
        self.doc.ids[name] = restored
        # Inverse actions and reopening must share one batch.
        batch = f"b{len(self.log) + 1}"
        self._events([dict(**e, origin="undo") for e in inverses], kind="direct_edit")
        self.log.append(
            dict(
                kind="resolution",
                seq=len(self.log) + 1,
                t=self._time(),
                by=self.by,
                batch=batch,
                change=name,
                decision="reopened",
                reopens=decision["seq"],
            )
        )

    @atomic
    def reject(
        self,
        names: str | Iterable[str] | None = None,
        *,
        group: str | None = None,
        author: str | None = None,
    ) -> None:
        selected = self.select(group=group, author=author) if names is None else names
        pending = list([selected] if isinstance(selected, str) else selected)
        for name in pending:
            node = self._pending(name)
            pending.extend(
                n.get("id")
                for n in self.doc.entries("aim-changes")
                if n.get("base") == name and n.get("id") not in pending
            )
            self._events(
                [dict(proposed=inline([node]))], kind="resolution", decision="rejected", change=name
            )
            self._remove(node)
            self._undo.append((self._state, self._state, name))
            self._redo.clear()

    def _retained_stacks(self) -> tuple[list[list[dict]], list[list[dict]]]:
        """Recover undo/redo choices from append-only batches after the baseline."""
        batches: list[list[dict]] = []
        for event in self.log:
            if event["kind"] == "baseline":
                batches.clear()
            if "action" not in event and event["kind"] != "resolution":
                continue
            if not batches or batches[-1][0]["batch"] != event["batch"]:
                batches.append([])
            batches[-1].append(event)
        active: list[list[dict]] = []
        undone: list[list[dict]] = []
        for batch in batches:
            reopened = next((e for e in batch if e.get("decision") == "reopened"), None)
            if reopened:
                index = next(
                    (
                        i
                        for i, b in enumerate(active)
                        if any(e.get("change") == reopened["change"] for e in b)
                    ),
                    None,
                )
                if index is not None:
                    undone.append(active.pop(index))
            elif batch[0].get("origin") == "undo":
                if active:
                    undone.append(active.pop())
            elif batch[0].get("origin") == "redo":
                if undone:
                    active.append(undone.pop())
            else:
                active.append(batch)
                if (
                    undone
                    and batch[0].get("change")
                    and batch[0].get("change") == undone[-1][0].get("change")
                ):
                    undone.pop()
                else:
                    undone.clear()
        return active, undone

    def _undo_retained(self) -> None:
        from .history import _inverse

        active, _ = self._retained_stacks()
        if not active:
            raise Broken("no retained edit remains before the baseline")
        batch = active[-1]
        after = self.doc.units()
        decision = next((e["change"] for e in batch if e["kind"] == "resolution"), None)
        if decision is not None:
            self.reopen(decision)
            before = self.doc.units()
        else:
            before = after
            for event in reversed(batch):
                before = apply_event(before, _inverse(event))
            self._install(before)
            self._events(changes(after, before), kind="direct_edit", origin="undo")
        self._redo.append((before, after, decision))

    @atomic
    def undo(self) -> None:
        if not self._undo:
            self._undo_retained()
            return
        before, after, decision = self._undo.pop()
        if self.doc.units() != after:
            raise Broken("document changed outside this session; reconcile it before undo")
        if decision is not None:
            self.reopen(decision)
        else:
            self._install(before)
            self._events(changes(after, before), kind="direct_edit", origin="undo")
        self._redo.append((before, after, decision))

    @atomic
    def redo(self) -> None:
        if not self._redo:
            _, undone = self._retained_stacks()
            if not undone:
                raise Broken("no undone edit to redo")
            batch = undone[-1]
            decision = next((e["change"] for e in batch if e["kind"] == "resolution"), None)
            before = self.doc.units()
            after = before
            for event in batch:
                if "action" in event:
                    after = apply_event(after, event)
            self._redo.append((before, after, decision))
        before, after, decision = self._redo.pop()
        if self.doc.units() != before:
            raise Broken("document changed since undo; reconcile before redo")
        if decision is not None:
            choice = next(
                e["decision"]
                for e in reversed(self.log)
                if e.get("change") == decision and e.get("decision") in ("accepted", "rejected")
            )
            if choice == "rejected":
                self.reject(decision)
            else:
                self.accept(decision)
            return
        self._install(after)
        self._events(changes(before, after), kind="direct_edit", origin="redo")
        self._undo.append((before, after, None))

    def clean(self) -> bytes:
        """Copy the current document without retained history."""
        from .tree import dumps

        doc = Document(self.save().decode())
        doc.body.kids = [
            n for n in doc.body.elements() if n.get("type") != "application/aim-history+jsonl"
        ]
        engine = doc.part("style", "aim-engine")
        assert engine is not None
        engine.raw = engine_css(doc)
        return dumps(doc)

    @atomic
    def reconcile(self) -> None:
        """Record a hand edit against the state retained in a snapshot history."""
        expected = retained_state(self.log, self.doc)
        actual = self.doc.units()
        self._state = actual
        actions = changes(expected, actual)
        if actions:
            self._events(actions, kind="direct_edit", origin="reconcile")
            self._undo.append((expected, actual, None))
            self._redo.clear()

    def save(self) -> bytes:
        from .registry import REG

        history = self.doc.part("script", "application/aim-history+jsonl")
        if history is None:
            history = Node("script", {"type": "application/aim-history+jsonl"})
            self.doc.body.kids.append(history)
            history.up = self.doc.body
        history.raw = "\n".join(map(json_line, self.log))
        engine = self.doc.part("style", "aim-engine")
        if engine is None:
            engine = Node("style", {"id": "aim-engine", "data-of": "0.6"})
            self.doc.body.kids.append(engine)
            engine.up = self.doc.body
        rank = {row[0]: i for i, row in enumerate(REG["file_order"])}

        def order(n: Node) -> int:
            key = n.tag
            if key == "script":
                key += " " + n.get("type")
            elif n.get("id") in ("page-parts", "aim-engine"):
                key += "#" + n.get("id")
            return rank.get(key, 99)

        ordered = sorted(
            (
                n
                for n in self.doc.body.elements()
                if any(isinstance(k, Node) or k.strip() for k in n.kids) or n.raw or n.tag == "main"
            ),
            key=order,
        )
        self.doc.body.kids = [*ordered]
        if engine not in self.doc.body.kids:
            self.doc.body.kids.append(engine)
            self.doc.body.kids.sort(key=lambda n: order(n) if isinstance(n, Node) else 99)
        engine.raw = engine_css(self.doc)
        return serialize(self.doc.root).encode()
