//! What became of every element and attribute of the source.
//!
//! The rule is turned round, so that nothing can be forgotten: a thing counts as taken over only
//! when the code that reads it says so. All the rest is listed by name.
use crate::{Result, aim::DEEPEST, fail};
use roxmltree::{Document, Node};
use std::{cell::Cell, collections::BTreeMap, fmt::Write};

const TAKEN: u32 = 1 << 31;
const OPENED: u32 = 1 << 30;

/// Marks for one XML part: two bits for the element, the others for its first 30 attributes.
pub struct Ledger(Vec<Cell<u32>>);

#[derive(Default)]
pub struct Report {
    pub elements: [usize; 2], // all, taken over
    pub attributes: [usize; 2],
    /// Characters of text that are in no paragraph of the result.
    pub lost_text: usize,
    /// Name: how often, and how many elements and attributes with all that is inside.
    pub listed: BTreeMap<String, [usize; 2]>,
    pub parts: BTreeMap<String, &'static str>,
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
                return fail("elements nested too deeply");
            }
            depth.resize(n.id().get_usize() + 1, own);
        }
        Ok(Self(vec![Cell::new(0); depth.len()]))
    }

    fn mark(&self, node: Node, bit: u32) {
        if let Some(cell) = self.0.get(node.id().get_usize()) {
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

    /// Takes back what was said about an element, and so about all inside.
    pub fn forget(&self, node: Node) {
        if let Some(cell) = self.0.get(node.id().get_usize()) {
            cell.set(0);
        }
    }

    /// The value of an attribute, without saying that it is taken over.
    pub fn look<'a>(node: Node<'a, '_>, name: &str) -> Option<&'a str> {
        node.attributes().find(|a| a.name() == name).map(|a| a.value())
    }

    /// The value of an attribute that is taken over.
    pub fn value<'a>(&self, node: Node<'a, '_>, name: &str) -> Option<&'a str> {
        let (i, found) = node.attributes().enumerate().find(|(_, a)| a.name() == name)?;
        self.mark(node, TAKEN | 1 << i.min(29));
        Some(found.value())
    }

    pub fn close(&self, doc: &Document, report: &mut Report) {
        self.walk(doc.root_element(), report);
    }

    fn walk(&self, node: Node, r: &mut Report) {
        let marks = self.0.get(node.id().get_usize()).map_or(0, Cell::get);
        let (name, attributes) = (name(node), node.attributes().len());
        if marks & (TAKEN | OPENED) == 0 {
            let (mut elements, mut inside, mut text) = (0, 0, 0);
            for n in node.descendants() {
                elements += usize::from(n.is_element());
                inside += n.attributes().len();
                if n.is_text()
                    && matches!(n.parent_element().map(|p| p.tag_name().name()), Some("t"))
                {
                    text += n.text().map_or(0, |t| t.chars().count());
                }
            }
            r.elements[0] += elements;
            r.attributes[0] += inside;
            r.lost_text += text;
            let above = node.parent_element().map(self::name).unwrap_or_default();
            r.list(format!("{above}/{name}"), elements + inside);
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
            if marks & 1 << i.min(29) != 0 {
                r.attributes[1] += 1;
            } else {
                r.list(format!("{name}@{}", a.name()), 1);
            }
        }
        for kid in node.children().filter(Node::is_element) {
            self.walk(kid, r);
        }
    }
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
