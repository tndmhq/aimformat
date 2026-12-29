"""Projection, retained events, and packaged parts."""

from __future__ import annotations

import base64
import datetime
import hashlib
import io
import json
import os
import re
import zipfile
from collections.abc import Callable
from typing import Any, TypedDict

from .content import text_of, wrap
from .decision import expected_state, parsed_states, verify_decision
from .registry import FITS, MOST, PARAGRAPHS, PICTURE, REG
from .tree import (
    Broken,
    Document,
    Node,
    TooMuch,
    attribute,
    block_lines,
    holds_blocks,
    inline,
    parse,
)


def sha(text: str | bytes) -> str:
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


PART_TAGS = {"main": "<main>", "page-parts": '<section id="page-parts">'}


def picture_hash(symbol: Node) -> str:
    """SHA-256 of the bytes of a picture, or of the markup of a drawing."""
    data = picture_bytes(symbol)
    return sha(inline(symbol.kids, True) if data is None else data)


def picture_bytes(symbol: Node) -> bytes | None:
    """The bytes of a stored picture; None for a drawing."""
    inner = symbol.elements()
    if [n.tag for n in inner] != ["image"]:
        return None
    try:
        return base64.b64decode(inner[0].get("href").partition(";base64,")[2], validate=True)
    except ValueError:
        return b""


def projection(units: list[tuple[str, str, str]], pictures: dict[str, str]) -> str:
    """The text whose SHA-256 is the document hash."""
    out, open_part = [], ""
    source: list[str] = []
    for part, target, lines in units:
        if part != open_part or part == "datalist":
            if open_part and open_part != "datalist":
                out.append("</section>" if open_part == "page-parts" else f"</{open_part}>")
            if part and part != "datalist":
                out.append(PART_TAGS.get(part, f"<{part}>"))
            open_part = part
        if target == "aim:styles":
            lines = "\n".join(['<style id="styles">', *([lines] if lines else []), "</style>"])
        (source if target == "aim:source" else out).append(lines)
    if open_part and open_part != "datalist":
        out.append("</section>" if open_part == "page-parts" else f"</{open_part}>")
    named = sorted(set(PICTURE.findall("\n".join(out))))
    out += [pictures[key] for key in named if key in pictures]
    return "\n".join([*out, *source]) + "\n"


class ProjectionHash:
    """Cache hash prefixes and picture references without changing projection bytes."""

    def __init__(self) -> None:
        self.chunks: list[str] = []
        self.prefixes: list[Any] = [hashlib.sha256()]
        self.references: dict[str, tuple[str, set[str]]] = {}

    def digest(self, units: list[tuple[str, str, str]], pictures: dict[str, str]) -> str:
        chunks: list[str] = []
        source: list[str] = []
        opened = ""
        named: set[str] = set()
        live: set[str] = set()
        for part, key, text in units:
            live.add(key)
            if part != opened or part == "datalist":
                if opened and opened != "datalist":
                    chunks.append("</section>" if opened == "page-parts" else f"</{opened}>")
                if part and part != "datalist":
                    chunks.append(PART_TAGS.get(part, f"<{part}>"))
                opened = part
            if key == "aim:styles":
                text = "\n".join(['<style id="styles">', *([text] if text else []), "</style>"])
            (source if key == "aim:source" else chunks).append(text)
            if key != "aim:source":
                cached = self.references.get(key)
                if cached is None or cached[0] != text:
                    cached = text, set(PICTURE.findall(text))
                    self.references[key] = cached
                named.update(cached[1])
        if opened and opened != "datalist":
            chunks.append("</section>" if opened == "page-parts" else f"</{opened}>")
        chunks.extend(pictures[key] for key in sorted(named) if key in pictures)
        chunks.extend(source)
        same = 0
        while same < min(len(chunks), len(self.chunks)) and chunks[same] == self.chunks[same]:
            same += 1
        self.prefixes = self.prefixes[: same + 1]
        for chunk in chunks[same:]:
            digest = self.prefixes[-1].copy()
            digest.update((chunk + "\n").encode())
            self.prefixes.append(digest)
        self.chunks = chunks
        for key in self.references.keys() - live:
            del self.references[key]
        return "sha256:" + self.prefixes[-1].hexdigest()


def doc_hash(units: list[tuple[str, str, str]], pictures: dict[str, str]) -> str:
    return "sha256:" + sha(projection(units, pictures))


def json_line(event: dict) -> str:
    text = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return text.replace("</", "<\\/").replace("<!--", "<\\u0021--")


def doc_hash_of(text: str) -> str:
    return "sha256:" + sha(text)


PARTS = ["main", "page-parts", "aim-comments", "aim-ranges", "datalist"]


def replay(
    doc: Document,
    log: list[dict],
    check_content: Callable[[dict, list[tuple[str, str, str]]], None] | None = None,
) -> list[tuple[str, str, str]]:
    with parsed_states():
        return _replay(doc, log, check_content)


def _replay(
    doc: Document,
    log: list[dict],
    check_content: Callable[[dict, list[tuple[str, str, str]]], None] | None = None,
) -> list[tuple[str, str, str]]:
    """Undo the events one by one from the document; ValueError when an event
    does not fit what is there. Returns the first version."""
    state = doc.units()
    hashes = ProjectionHash()
    pictures = doc.pictures

    def index(target: str) -> int:
        found = [i for i, u in enumerate(state) if u[1] == target]
        if not found:
            raise ValueError(f"{target} is not there")
        return found[0]

    def insert(target: str, lines: str, anchor: dict) -> None:
        part, after = anchor["in"], anchor["after"]
        if after is not None:
            place = index(after) + 1
        else:
            ranks = [
                PARTS.index(u[0]) if u[0] else (99 if u[1] == "aim:source" else -1) for u in state
            ]
            place = sum(r < PARTS.index(part) for r in ranks)
        state.insert(place, (part, target, lines))

    def take(target: str, anchor: dict) -> str:
        i = index(target)
        part, _, lines = state.pop(i)
        before = state[i - 1][1] if i and state[i - 1][0] == part else None
        if {"in": part, "after": before} != anchor:
            raise ValueError(f"{target} stands elsewhere")
        return lines

    lane, first = Lane(doc), {}
    batches: dict[str, set[str]] = {}
    effects: dict[tuple[str, str], list[dict]] = {}
    after: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
    reopenings = reopened_decisions(log)
    for event in log:
        if event["kind"] == "resolution":
            batches.setdefault(event["batch"], set()).add(event["change"])
            if "action" in event:
                effects.setdefault((event["change"], event["batch"]), []).append(event)
            if "proposed" in event:
                first[event["change"], event["batch"]] = event["proposed"]
    following: dict[int, tuple[str, str]] = {}
    for event in log:
        if event.get("origin") == "follow" and "action" in event:
            names = batches.get(event["batch"], set())
            if len(names) == 1:
                key = next(iter(names)), event["batch"]
                following[event["seq"]] = key
                effects.setdefault(key, []).append(event)
    for event in reversed(log):
        where = f"event {event['seq']}: "
        if "doc_hash" in event and hashes.digest(state, pictures) != event["doc_hash"]:
            if event["kind"] != "baseline":
                raise ValueError(where + "the document had another hash")
        action, target = event.get("action"), event.get("target", "")
        key = following.get(event["seq"], (event.get("change", ""), event.get("batch", "")))
        if (
            (event["kind"] == "resolution" or event["seq"] in following)
            and action
            and key not in after
        ):
            after[key] = state.copy()
        try:
            if event["kind"] == "resolution" and action:
                change = read_change(first[event["change"], event["batch"]])
                if wrong := misled(change, event, "proposed" in event):
                    raise ValueError(f"{event['change']}: {wrong}")
        except (ValueError, LookupError) as e:
            raise ValueError(where + str(e)) from e
        if action == "modify":
            i = index(target)
            part, _, text = state[i]
            old, new = event.get("before"), event.get("after")
            if "line" in event:
                lines, at = text.split("\n"), event["line"] - 1
                size = len(new.split("\n")) if new is not None else 0
                if at > len(lines) or lines[at : at + size] != (
                    new.split("\n") if new is not None else []
                ):
                    raise ValueError(where + target)
                lines[at : at + size] = old.split("\n") if old is not None else []
                text = "\n".join(lines)
            elif text != new:
                raise ValueError(where + target)
            else:
                text = old or ""
            state[i] = (part, target, text)
        elif action == "add":
            if take(target, event["anchor"]) != event["after"]:
                raise ValueError(where + target)
        elif action == "delete":
            insert(target, event["before"], event["anchor"])
        elif action == "move":
            insert(target, take(target, event["to"]), event["from"])
        try:  # the document is now as it was when this was decided
            if check_content is not None and ("proposed" in event or "base" in event):
                check_content(event, state)
            if event["seq"] in reopenings:
                lane.reopen(reopenings[event["seq"]])
            if event["kind"] == "resolution" and "proposed" in event and key in effects:
                verify_decision(state, after.pop(key), read_change(event["proposed"]), effects[key])
            lane.before(event, batches.get(event.get("batch", ""), set()), state)
        except (ValueError, LookupError) as e:
            raise ValueError(where + str(e)) from e
    return state


def event_error(event: dict) -> str:
    """What is wrong with an event taken alone, or an empty string."""
    history = REG["history"]
    fields = history["events"].get(str(event.get("kind")))
    if not fields:
        return f"kind {event.get('kind')}"
    missing = set(fields["required"]) - event.keys()
    extra = event.keys() - {*fields["required"], *fields["optional"]}
    if missing or extra:
        return " ".join(sorted(missing | extra))
    fits = {
        "number": lambda v: type(v) is int and v > 0,
        "text": lambda v: isinstance(v, str),
        "time": lambda v: isinstance(v, str) and is_time(v),
        "hash": lambda v: isinstance(v, str) and re.fullmatch("sha256:[0-9a-f]{64}", v),
        "object": lambda v: isinstance(v, dict),
        "object or text": lambda v: isinstance(v, str if event["kind"] == "upgrade" else dict),
        "list": lambda v: isinstance(v, list),
        "true": lambda v: v is True,
        "any": lambda v: True,
    }
    for name, value in event.items():
        empty = value == "" and name not in ("before", "after")
        if empty or not fits[history["fields"][name][0]](value):
            return f"{name}: {str(value)[:40]}"
    origin = event.get("source") if event["kind"] == "baseline" else None
    if origin is not None:
        sound_one = isinstance(origin, dict) and origin.keys() == {"name", "sha256"}
        if not sound_one or not all(isinstance(v, str) and v for v in origin.values()):
            return "source"
        if not re.fullmatch("[0-9a-f]{64}", origin["sha256"]):
            return "source"
    if "snapshot" in event and not all(isinstance(line, str) for line in event["snapshot"]):
        return "snapshot"
    needs = {"add": {"after", "anchor"}, "delete": {"before", "anchor"}, "move": {"from", "to"}}
    needs["modify"] = set() if {"before", "after"} & event.keys() else {"before"}
    if "line" not in event:
        needs["modify"] = {"before", "after"}
    may = {**needs, "modify": {"before", "after", "line"}}.get(str(event.get("action")), set())
    holds = {"before", "after", "line", "anchor", "from", "to", "target"} & event.keys()
    if event["kind"] in ("direct_edit", "resolution") and holds - may - {"target"}:
        return f"{event.get('action')} with {' '.join(sorted(holds - may))}"
    if event["kind"] == "baseline" and len({"snapshot", "units"} & event.keys()) != 1:
        return "one of `snapshot` and `units`"
    if "action" in event:
        if event["action"] not in history["actions"] or "target" not in event:
            return "action"
        if lacks := needs.get(event["action"], set()) - event.keys():
            return f"{event['action']} without {' '.join(sorted(lacks))}"
        for name in {"anchor", "from", "to"} & event.keys():
            place = event[name]
            if place.keys() != {"in", "after"} or place["in"] not in PARTS:
                return name
    elif event["kind"] == "direct_edit" or "target" in event:
        return "action"
    if event.get("origin", "user") not in history["origins"]:
        return "origin"
    if event["kind"] != "resolution":
        return ""
    if event["decision"] not in history["decisions"]:
        return f"decision {event['decision']}"
    if event["decision"] == "reopened":
        if "reopens" not in event or {"action", "base", "tweaked", "proposed"} & event.keys():
            return "a reopening names the earlier decision and has no action"
        return ""
    if "reopens" in event:
        return "only a reopening names an earlier decision"
    if event["decision"] == "rejected" and {"action", "base", "tweaked"} & event.keys():
        return "a rejected change leaves the document as it is"
    base = event.get("base", {"before": "", "after": ""})
    if base.keys() != {"before", "after"} or not all(isinstance(v, str) for v in base.values()):
        return "base"
    if "base" in event and "action" in event:
        return "base"
    if not {"action", "base", "proposed"} & event.keys():
        return "a decision without `proposed`"
    if event["decision"] == "accepted" and not {"action", "base"} & event.keys():
        return "accepted, and neither the document nor its base changes"
    return ""


# What a change says about its place. It follows the text, and has no event.
PLACE = {"base", "in", "of", "to", "after", "on", "end", "n", "pos"}
# The actions that a kind of change can lead to: on its own block, on the notes
# that go or come with it, on rules that a new look needs.
LEADS_TO = {
    "": {"modify", "add", "delete"},
    "add": {"add", "modify"},
    "delete": {"delete", "modify"},
    "move": {"move", "modify", "add", "delete"},  # the last three into or out of a cell
    "join": {"modify", "delete", "move"},
    "split": {"modify", "add", "move"},
    "format": {"modify"},
}


def read_change(markup: str) -> Node:
    """A pending change as an event holds it."""
    try:
        found = parse(markup)[0].elements()
    except Broken as e:
        raise ValueError(f"not a change: {e}") from e
    if [n.tag for n in found] != ["aim-change"] or inline(found) != markup:
        raise ValueError(f"not a change: {markup[:60]}")
    return found[0]


def news(change: Node, all_of_it: bool = False) -> str:
    """What a change says that is new: who, when, why, which kind, and the new
    words or blocks. Its place and the words it quotes follow the text."""
    attrs = [a for a in change.attrs if a not in PLACE or all_of_it]
    head = " ".join(attribute(a, change.attrs[a]) for a in sorted(attrs))
    kids = change.kids
    if not change.get("kind"):
        kids = [k for k in kids if isinstance(k, Node) and k.tag in ("ins", "aside")]
    elif change.get("kind") == "format":
        kids = [*change.elements()]
    return head + inline(kids)


def shown(lines: str) -> str | None:
    """The text of the lines of an event; None when they are only a part."""
    try:
        root = parse(lines)[0]
    except Broken:
        return None
    leaves = [n for n in root.walk() if n.tag in (*PARAGRAPHS, "td", "aside", "figure")]
    return "\n".join(text_of(n) for n in leaves if not holds_blocks(n))


def replaced(before: str, after: str, old: str, new: str) -> bool:
    """Whether ``after`` is ``before`` with one ``old`` replaced by ``new``."""
    if len(after) - len(before) != len(new) - len(old):
        return False
    same = len(os.path.commonprefix([before, after]))
    end = len(os.path.commonprefix([before[::-1], after[::-1]]))
    at = before.find(old, max(0, len(before) - len(old) - end))
    while 0 <= at <= same:
        if after.startswith(new, at):
            return True
        at = before.find(old, at + 1)
    return False


def words_of(change: Node) -> tuple[str, str]:
    """The text that a change of words quotes, and what it makes of it."""
    kids = [k for k in change.kids if isinstance(k, str) or k.tag != "aside"]
    texts = [(k.tag if isinstance(k, Node) else "", text_of(wrap(k))) for k in kids]
    old = "".join(t for tag, t in texts if tag != "ins")
    return old, "".join(t for tag, t in texts if tag != "del")


def lands_in(change: Node) -> str:
    """The id that a change names for its place."""
    return (change.get("of") or change.get("in") or change.get("after")).split(" ")[0]


def misled(change: Node, event: dict, first: bool) -> str:
    """Whether an accepted change can have led to its event; ``tweaked`` says
    that a person changed what it proposed."""
    kind, action = change.get("kind"), event["action"]
    before, after = event.get("before", ""), event.get("after", "")
    if action not in LEADS_TO.get(kind, set()):
        return f"{kind or 'a change of words'} does not lead to {action}"
    if kind == "delete" and event.get("tweaked"):
        return "a deletion cannot be tweaked"
    named = lands_in(change)
    own = event["target"] == named or f' id="{named}"' in before + after
    if kind == "add" and action == "add":
        new = {k.get("id"): "\n".join(block_lines(k)) for k in change.elements()}
        if (new.get(event["target"]) == after) == bool(event.get("tweaked")):
            return "`tweaked` and the block it adds do not agree"
    old, new_ones = shown(before), shown(after)
    if not own or action != "modify" or old is None or new_ones is None:
        return ""
    if kind == "" and words_of(change)[0] not in old:
        return "it quotes other words"
    if kind == "" and replaced(old, new_ones, *words_of(change)) == bool(event.get("tweaked")):
        return "`tweaked` and the words it proposes do not agree"
    if kind == "format" and old != new_ones:
        return "a format change with other words"
    if kind == "format" and change.get("of") == event["target"]:
        block, style = parse(after)[0].elements()[0], change.get("as")
        plain_tag = style in (*PARAGRAPHS, "none")
        looks = [*([] if plain_tag or not style else [style]), *change.classes]
        same = [block.classes, block.get("style"), block.get("dir"), block.get("data-look")]
        asked = [looks, change.get("style"), change.get("dir"), change.get("data-look")]
        as_asked = same == asked and (style not in PARAGRAPHS or block.tag == style)
        if as_asked == bool(event.get("tweaked")):
            return "`tweaked` and the look it proposes do not agree"
    return ""


def landed(change: Node, event: dict, state: list[tuple[str, str, str]]) -> bool:
    """Whether new or moved blocks stand where the change says: behind
    ``after`` with its notes and the figures at it. ``state`` is that before."""
    if event.get("action") not in ("add", "move") or change.get("in") or event.get("tweaked"):
        return True
    place, name = event["anchor" if event["action"] == "add" else "to"], change.get("after")
    order = [u[1] for u in state if u[1] != event["target"]]
    if not name or name not in order:
        return bool(name) or change.get("kind") not in ("add", "move") or place["after"] is None
    if change.get("kind") not in ("add", "move"):
        return True
    if place["after"] not in order[order.index(name) :]:
        return False
    texts = {u[1]: u[2] for u in state}
    between = order[order.index(name) + 1 : order.index(place["after"]) + 1]
    return all(texts[k].startswith(("<aside", "<figure")) for k in between)


def results(text: str, change: Node) -> list[str]:
    """What a change of words can make of a text that holds its block."""
    old, new = words_of(change)
    starts = [m.start() for m in re.finditer(f"(?={re.escape(old)})", text)][:50] if old else [0]
    return [text[:at] + new + text[at + len(old) :] for at in starts]


def into_the_base(change: Node, both: dict[str, Node], text: str | None, tweaked: bool) -> str:
    """Whether a change that was accepted into its base made ``after`` of
    ``before``. ``text`` is that of the block of the base."""
    before, after = both["before"], both["after"]
    if before.attrs != after.attrs or before.get("id") != change.get("base"):
        return "the base has other attributes"
    if before.get("kind") == "add":
        pairs = list(zip(before.elements(), after.elements(), strict=False))
        other = [(a, b) for a, b in pairs if inline([a]) != inline([b])]
        if change.get("kind") or change.get("in").split(" ")[0] == before.get("id"):
            return ""
        if len(before.elements()) != len(after.elements()) or len(other) != 1:
            return "the base has other blocks"
        old, new = (shown(inline([n])) or "" for n in other[0])
        fits = lands_in(change) == other[0][0].get("id")
        as_asked = replaced(old, new, *words_of(change))
        return "" if fits and as_asked != tweaked else "the base reads otherwise"
    if change.get("kind") or before.get("kind"):
        return ""
    if lands_in(change) != lands_in(before) or text is None:
        return f"it is about {lands_in(change)}, the base about {lands_in(before)}"
    if words_of(before)[0] != words_of(after)[0]:
        return "the base quotes other words"
    texts = ((a, b) for a in results(text, before) for b in results(text, after))
    if any(replaced(a, b, *words_of(change)) for a, b in texts) == tweaked:
        return "the base does not read as this change makes it"
    return ""


def _action(event: dict) -> dict:
    names = {"action", "target", "before", "after", "line", "anchor", "from", "to"}
    return {k: event[k] for k in names & event.keys()}


def _inverse(event: dict) -> dict:
    action = event["action"]
    swapped = {"before": "after", "after": "before", "from": "to", "to": "from"}
    inverted = {swapped.get(k, k): value for k, value in _action(event).items()}
    inverted["action"] = {"add": "delete", "delete": "add"}.get(action, action)
    return inverted


def reopened_decisions(log: list[dict]) -> dict[int, dict]:
    """Index the retained decisions taken back, in sequence order."""
    active: dict[str, dict] = {}
    result: dict[int, dict] = {}
    effects: dict[tuple[str, str], list[dict]] = {}
    reversals: dict[str, list[dict]] = {}
    settled = {e["batch"]: e["change"] for e in log if e["kind"] == "resolution"}
    for event in log:
        if event.get("origin") == "follow" and event.get("batch") in settled:
            effects.setdefault((event["batch"], settled[event["batch"]]), []).append(event)
        if event["kind"] == "resolution" and "action" in event:
            effects.setdefault((event["batch"], event["change"]), []).append(event)
        if event["kind"] == "direct_edit" and event.get("origin") == "undo":
            reversals.setdefault(event["batch"], []).append(_action(event))
    for event in log:
        if event["kind"] != "resolution":
            continue
        name = event["change"]
        if event["decision"] == "reopened":
            earlier = active.get(name)
            if earlier is None or earlier["seq"] != event.get("reopens"):
                raise ValueError(f"event {event['seq']}: no active decision of {name} to reopen")
            reopened_at = datetime.datetime.fromisoformat(event["t"][:-1])
            decided_at = datetime.datetime.fromisoformat(earlier["t"][:-1])
            if reopened_at < decided_at:
                raise ValueError(f"event {event['seq']}: reopening predates its decision")
            changes = effects.get((earlier["batch"], name), [])
            undo = reversals.get(event["batch"], [])
            # Other decisions in the same undo batch have their own inverses.
            if changes and not all(_inverse(e) in undo for e in changes):
                raise ValueError(f"event {event['seq']}: reopening lacks the inverse edits")
            result[event["seq"]] = active.pop(name)
        elif "proposed" in event:
            if name in active:
                raise ValueError(f"{name} was already settled without reopening")
            active[name] = event
    return result


class Lane:
    """The pending changes, followed backwards through the history."""

    def __init__(self, doc: Document):
        entries = [n for n in doc.entries("aim-changes") if n.tag == "aim-change"]
        self.now = {n.get("id"): n for n in entries}
        self.moved: set[str] = set()  # those whose place may have followed the text

    def same(self, a: Node, b: Node) -> bool:
        exact = a.get("id") not in self.moved
        return inline([a]) == inline([b]) if exact else news(a) == news(b)

    def before(self, event: dict, batch: set[str], state: list[tuple[str, str, str]]) -> None:
        """Take one event back; ValueError when it does not fit."""
        if "action" in event:
            self.moved |= self.now.keys()
        if event["kind"] == "resolution" and "proposed" in event:
            self.settle(event, batch, state)

    def reopen(self, earlier: dict) -> None:
        name = earlier["change"]
        restored = read_change(earlier["proposed"])
        pending = self.now.pop(name, None)
        if pending is None or not self.same(pending, restored):
            raise ValueError(f"{name} was not restored by reopening")
        if "base" in earlier:
            before = read_change(earlier["base"]["before"])
            after = read_change(earlier["base"]["after"])
            base = before.get("id")
            if base not in self.now or not self.same(self.now[base], before):
                raise ValueError(f"reopening did not restore {base}")
            self.now[base] = after

    def settle(self, event: dict, batch: set[str], state: list[tuple[str, str, str]]) -> None:
        change, name = read_change(event["proposed"]), event["change"]
        kind, at = change.get("kind"), change.attrs.get("at")
        if change.get("id") != name or ("kind" in change.attrs and kind not in LEADS_TO):
            raise ValueError(f"`proposed` is not {name}")
        if at is not None and not is_time(at):
            raise ValueError(f"{name}: at={at!r}")
        place = lands_in(change)
        inside = f' id="{place}"'
        holds = next((u for u in state if u[1] == place), None) if place else None
        holds = holds or next((u for u in state if place and inside in u[2]), None)
        if place and holds is None and kind != "format":
            if not any(inside in inline([n]) for n in self.now.values()):
                raise ValueError(f"{name} is about {place}, which was not there")
        if not landed(change, event, state):
            raise ValueError(f"{name} landed elsewhere than behind {change.get('after') or '-'}")
        base, again = change.get("base"), self.now.get(name)
        if again is not None and not self.same(again, change):
            raise ValueError(f"{name} is another one later")
        if again is not None:
            raise ValueError(f"{name} is settled and still pending without reopening")
        if "action" in event and base:
            raise ValueError(f"{name} went into the document before its base {base}")
        if "base" in event:
            both = {k: read_change(v) for k, v in event["base"].items()}
            from .decision import project_bases, state_document

            before_base, effective_base = project_bases(state, both["before"], self.now)
            if both["before"].attrs != both["after"].attrs or both["before"].get("id") != base:
                raise ValueError("the base has other attributes")
            if event.get("tweaked"):
                target = state_document(before_base).at(effective_base.get("in"))
                text = text_of(target) if target is not None else None
                if wrong := into_the_base(change, both, text, True):
                    raise ValueError(wrong)
            else:
                original, effective_change = project_bases(
                    state, change, {**self.now, base: both["before"]}
                )
                _, effective_after = project_bases(state, both["after"], self.now)
                claimed = expected_state(before_base, effective_after)
                if expected_state(original, effective_change) != claimed:
                    raise ValueError("the accepted change does not give the retained base")
            later = self.now.get(base)
            if later is None:
                raise ValueError(f"{base} is neither pending nor settled later")
            back = again is not None and self.same(later, both["before"])  # undone since
            if not back and not self.same(later, both["after"]):
                raise ValueError(f"{base} reads otherwise later")
            self.now[base] = both["before"]
            self.moved.discard(base)
        elif base and base not in self.now and base not in batch:
            raise ValueError(f"the base {base} was not pending")
        self.now[name] = change
        self.moved.discard(name)


class KeptSource(TypedDict):
    parts: dict[str, bytes]
    manifest: dict[str, Any]
    first: str


def read_source(data: bytes) -> KeptSource:
    """The kept parts, unpacked within the limits."""
    room = MOST["all kept parts"]
    parts: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if len(z.infolist()) > MOST["number of kept parts"]:
            raise TooMuch("too many entries")
        for item in z.infolist():
            name = item.filename
            if name.startswith("/") or ".." in name.split("/") or re.search(r"[\\:\x00]", name):
                raise ValueError(f"name of a part: {name}")
            if name in parts:
                raise ValueError(f"twice in the archive: {name}")
            limit = min(room, MOST["one kept part"])
            if item.file_size > limit:
                raise TooMuch("kept parts")
            with z.open(item) as f:
                content = f.read(limit + 1)
            room -= len(content)
            if room < 0 or len(content) > MOST["one kept part"]:
                raise TooMuch("kept parts")
            parts[name] = content
    return {
        "parts": parts,
        "manifest": json.loads(parts["aim/manifest.json"]),
        "first": parts["aim/first.html"].decode(),
    }


def picture_size(kind: str, data: bytes) -> tuple[int, int] | None:
    """Width and height that the bytes of a picture state; None when they are
    not a picture of this kind. A drawing in a file has no size to check."""

    def big(a: int, b: int) -> int:
        return int.from_bytes(data[a:b], "big")

    def small(a: int, b: int) -> int:
        return int.from_bytes(data[a:b], "little")

    if kind == "image/png" and data[:8] == b"\x89PNG\r\n\x1a\n":
        return big(16, 20), big(20, 24)
    if kind == "image/gif" and data[:6] in (b"GIF87a", b"GIF89a"):
        return small(6, 8), small(8, 10)
    if kind == "image/bmp" and data[:2] == b"BM":
        return small(18, 22), abs(int.from_bytes(data[22:26], "little", signed=True))
    if kind == "image/webp" and data[:4] + data[8:12] == b"RIFFWEBP":
        if data[12:16] == b"VP8X":
            return small(24, 27) + 1, small(27, 30) + 1
        if data[12:16] == b"VP8L":
            return (small(21, 25) & 0x3FFF) + 1, (small(21, 25) >> 14 & 0x3FFF) + 1
        return small(26, 28) & 0x3FFF, small(28, 30) & 0x3FFF
    at = 2 if kind == "image/jpeg" and data[:2] == b"\xff\xd8" else len(data)
    while at + 9 < len(data) and data[at] == 0xFF:
        if 0xC0 <= data[at + 1] <= 0xCF and data[at + 1] not in (0xC4, 0xC8, 0xCC):
            return big(at + 7, at + 9), big(at + 5, at + 7)
        at += 2 + big(at + 2, at + 4)
    return None


def a_day(text: str) -> bool:
    """Whether a date or a time names a day that exists."""
    try:
        return bool(datetime.date(*map(int, text[:10].split("-"))))
    except ValueError:
        return False


def is_time(text: str) -> bool:
    return bool(FITS["at"].fullmatch(text)) and a_day(text)
