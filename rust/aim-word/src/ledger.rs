//! What became of every element and attribute of the source.
//!
//! The rule is turned round, so that nothing can be forgotten: a thing counts as taken over only
//! when a writer or an equivalence check accounts for it. All the rest is listed by name.
use crate::{Result, aim::DEEPEST, fail};
use roxmltree::{Document, Node};
use std::{
    cell::Cell,
    collections::{BTreeMap, HashSet},
    fmt::Write,
};

const TAKEN: u8 = 1;
const OPENED: u8 = 2;

/// Node outcomes and exact, independently addressable attribute outcomes.
pub struct Ledger {
    nodes: Vec<Cell<u8>>,
    attributes: std::cell::RefCell<HashSet<(usize, usize)>>,
    text: std::cell::RefCell<BTreeMap<(usize, char), usize>>,
}

/// Source facts attached to a candidate formatting projection. Parsing only
/// creates receipts. The serializer commits them when it emits the projection.
#[derive(Debug, Default)]
pub struct Evidence {
    nodes: Vec<usize>,
    attributes: Vec<(usize, usize)>,
}

impl Evidence {
    pub fn take(&mut self, node: Node) {
        self.nodes.push(node.id().get_usize());
    }

    pub fn carried_attribute(&mut self, node: Node, name: &str) {
        if let Some(i) = node.attributes().position(|a| word_attribute(node, a, name)) {
            self.take(node);
            self.attributes.push((node.id().get_usize(), i));
        }
    }
}

#[derive(Default)]
pub struct Report {
    pub elements: [usize; 2], // all, taken over
    pub attributes: [usize; 2],
    /// Characters of text that are in no paragraph of the result.
    pub lost_text: usize,
    pub changed_characters: BTreeMap<char, usize>,
    /// Name: how often, and how many elements and attributes with all that is inside.
    pub listed: BTreeMap<String, [usize; 2]>,
    pub parts: BTreeMap<String, &'static str>,
    substituted: HashSet<(&'static str, usize, char)>,
    omitted: BTreeMap<&'static str, Vec<std::ops::Range<usize>>>,
}

impl Ledger {
    /// Refuses a part that is nested deeper than any program writes it, because the code that
    /// reads it goes down with it.
    pub fn of(doc: &Document) -> Result<Self> {
        // the ids of nodes are their places in document order, so a parent comes first
        let mut depth: Vec<usize> = Vec::new();
        for n in doc.descendants() {
            let above = n.parent().and_then(|p| depth.get(p.id().get_usize()));
            let own = above.map_or(0, |d| d + 1);
            if own > DEEPEST {
                return fail("XML_DEPTH: elements nested too deeply");
            }
            depth.resize(n.id().get_usize() + 1, own);
        }
        Ok(Self {
            nodes: vec![Cell::new(0); depth.len()],
            attributes: Default::default(),
            text: Default::default(),
        })
    }

    pub fn accept(&self, evidence: &Evidence) {
        for &id in &evidence.nodes {
            if let Some(cell) = self.nodes.get(id) {
                cell.set(cell.get() | TAKEN);
            }
        }
        self.attributes.borrow_mut().extend(&evidence.attributes);
    }

    fn mark(&self, node: Node, bit: u8) {
        if let Some(cell) = self.nodes.get(node.id().get_usize()) {
            cell.set(cell.get() | bit);
        }
    }

    pub fn take(&self, node: Node) {
        self.mark(node, TAKEN);
    }

    /// What is inside is read, the thing itself is listed.
    pub fn open(&self, node: Node) {
        self.mark(node, OPENED);
    }

    /// The value of an attribute, without saying that it is taken over.
    pub fn look<'a>(node: Node<'a, '_>, name: &str) -> Option<&'a str> {
        node.attributes().find(|a| word_attribute(node, *a, name)).map(|a| a.value())
    }

    pub fn carried_attribute(&self, node: Node, name: &str) {
        if let Some(i) = node.attributes().position(|a| word_attribute(node, a, name)) {
            self.take(node);
            self.attributes.borrow_mut().insert((node.id().get_usize(), i));
        }
    }

    pub fn replaced_character(&self, node: Node, c: char) {
        *self.text.borrow_mut().entry((node.range().start, c)).or_default() += 1;
    }

    pub fn close(&self, doc: &Document, part: &'static str, report: &mut Report) {
        let mut omitted = Vec::new();
        self.walk(doc.root_element(), report, &mut omitted);
        report.omitted.insert(part, omitted);
        for (&(offset, c), &n) in &*self.text.borrow() {
            report.substituted.insert((part, offset, c));
            report.lost_text += n;
            *report.changed_characters.entry(c).or_default() += n;
        }
    }

    fn walk(&self, node: Node, r: &mut Report, omitted: &mut Vec<std::ops::Range<usize>>) {
        let marks = self.nodes.get(node.id().get_usize()).map_or(0, Cell::get);
        let (name, attributes) = (name(node), node.attributes().len());
        if marks & (TAKEN | OPENED) == 0 {
            let (mut elements, mut inside, mut text) = (0, 0, 0);
            for n in node.descendants() {
                elements += usize::from(n.is_element());
                inside += n.attributes().len();
                if n.is_text()
                    && matches!(
                        n.parent_element().map(|p| p.tag_name().name()),
                        Some("t" | "delText")
                    )
                {
                    text += n.text().map_or(0, |t| t.chars().count());
                }
            }
            r.elements[0] += elements;
            r.attributes[0] += inside;
            r.lost_text += text;
            let above = node.parent_element().map(self::name).unwrap_or_default();
            r.list(format!("{above}/{name}"), elements + inside);
            omitted.push(node.range());
            return;
        }
        r.elements[0] += 1;
        if marks & TAKEN != 0 {
            r.elements[1] += 1;
        } else {
            r.list(format!("{name} (what is inside is read)"), 1);
        }
        r.attributes[0] += attributes;
        for (i, a) in node.attributes().enumerate() {
            if self.attributes.borrow().contains(&(node.id().get_usize(), i)) {
                r.attributes[1] += 1;
            } else {
                r.list(format!("{name}@{}", a.name()), 1);
            }
        }
        for kid in node.children().filter(Node::is_element) {
            self.walk(kid, r, omitted);
        }
    }
}

fn word_attribute(node: Node, attr: roxmltree::Attribute, name: &str) -> bool {
    attr.name() == name
        && (attr.namespace() == node.tag_name().namespace()
            || name == "space" && attr.namespace() == Some("http://www.w3.org/XML/1998/namespace"))
}

/// `w:p`, whatever prefix the file uses.
fn name(node: Node) -> String {
    let tag = node.tag_name();
    match node.lookup_prefix(tag.namespace().unwrap_or_default()) {
        Some(prefix) if !prefix.is_empty() => format!("{prefix}:{}", tag.name()),
        _ => tag.name().to_owned(),
    }
}

impl Report {
    pub fn substituted(&self, offset: usize, c: char) -> bool {
        self.substituted.contains(&("document", offset, c))
    }

    pub fn omitted(&self, part: &str, at: usize) -> bool {
        self.omitted.get(part).is_some_and(|ranges| {
            let i = ranges.partition_point(|r| r.end <= at);
            ranges.get(i).is_some_and(|r| r.contains(&at))
        })
    }

    pub fn list(&mut self, what: String, things: usize) {
        let entry = self.listed.entry(what).or_default();
        entry[0] += 1;
        entry[1] += things;
    }

    /// Everything of the source is either taken over or listed.
    pub fn balances(&self) -> bool {
        let listed: usize = self.listed.values().map(|v| v[1]).sum();
        let all = self.elements[0] + self.attributes[0];
        all == self.elements[1] + self.attributes[1] + listed
    }

    pub fn json(&self) -> String {
        let mut out = String::from("{");
        let _ = write!(
            out,
            r#""attributes":{:?},"balances":{},"elements":{:?},"listed":{{"#,
            self.attributes,
            self.balances(),
            self.elements
        );
        for (i, (name, n)) in self.listed.iter().enumerate() {
            let _ = write!(out, "{}{}:{n:?}", if i > 0 { "," } else { "" }, quoted(name));
        }
        out.push_str(r#"},"changed_characters":{"#);
        for (i, (c, n)) in self.changed_characters.iter().enumerate() {
            let _ = write!(out, "{}\"U+{:04X}\":{n}", if i == 0 { "" } else { "," }, *c as u32);
        }
        let _ = write!(out, r#"}},"lost_text":{},"parts":{{"#, self.lost_text);
        for (i, (name, state)) in self.parts.iter().enumerate() {
            let _ = write!(out, "{}{}:\"{state}\"", if i > 0 { "," } else { "" }, quoted(name));
        }
        out + "}}"
    }
}

pub fn quoted(text: &str) -> String {
    let mut out = String::from('"');
    for c in text.chars() {
        match c {
            '"' | '\\' => out.extend(['\\', c]),
            c if c < ' ' => {
                let _ = write!(out, "\\u{:04x}", c as u32);
            }
            c => out.push(c),
        }
    }
    out + "\""
}
