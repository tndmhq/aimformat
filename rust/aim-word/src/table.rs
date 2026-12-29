//! Lines around cells: read from Word XML or from declarations, written as either.
use crate::{
    aim,
    ledger::Ledger,
    look::{Colour, Hex, hex},
};
use roxmltree::Node;
use std::fmt::Write;

#[derive(Clone, Copy, PartialEq, Debug)]
pub struct Line {
    kind: &'static str, // the same word in CSS and, `solid` aside, in Word
    eighths: u16,
    colour: Option<Colour>,
}

const KINDS: [(&str, &str); 5] = [
    ("none", "nil"),
    ("solid", "single"),
    ("dotted", "dotted"),
    ("dashed", "dashed"),
    ("double", "double"),
];
const SIDES: [(&str, &str, &str); 6] = [
    ("border-top", "top", "top"),
    ("border-right", "right", "end"),
    ("border-bottom", "bottom", "bottom"),
    ("border-left", "left", "start"),
    ("--inside-h", "insideH", "insideH"),
    ("--inside-v", "insideV", "insideV"),
];
/// The order of the schema: top, left, bottom, right, then the two inside.
const IN_WORD: [usize; 6] = [0, 3, 2, 1, 4, 5];

#[derive(Clone, Default, PartialEq, Debug)]
pub struct Borders(pub [Option<Line>; 6]);

impl Borders {
    /// `w:tblBorders` or `w:tcBorders`.
    pub fn read(n: Node, ledger: &Ledger) -> Self {
        let mut out = Self::default();
        ledger.take(n);
        for edge in n.children().filter(Node::is_element) {
            let name = edge.tag_name().name();
            let Some(i) = SIDES.iter().position(|s| s.1 == name || s.2 == name) else { continue };
            ledger.take(edge);
            let val = Ledger::look(edge, "val").unwrap_or("nil");
            let kind = KINDS.iter().find(|k| k.1 == val || k.0 == val).map(|k| k.0);
            if kind.is_some() {
                ledger.value(edge, "val"); // else drawn as a plain line, and listed
            }
            let eighths = Ledger::look(edge, "sz").and_then(|v| v.parse().ok()).unwrap_or(4);
            if (2..=96).contains(&eighths) || kind == Some("none") {
                ledger.value(edge, "sz");
            }
            let colour = Ledger::look(edge, "color").and_then(hex);
            if colour.is_some() || Ledger::look(edge, "color") == Some("auto") {
                ledger.value(edge, "color");
            }
            if Ledger::look(edge, "space") == Some("0") {
                ledger.value(edge, "space");
            }
            out.0[i] = Some(match kind {
                Some("none") => Line { kind: "none", eighths: 0, colour: None },
                kind => {
                    Line { kind: kind.unwrap_or("solid"), eighths: eighths.clamp(2, 96), colour }
                }
            });
        }
        out
    }

    pub fn under(&self, other: &Self) -> Self {
        Self(std::array::from_fn(|i| other.0[i].or(self.0[i])))
    }

    /// The declarations for the lines round the thing, and those for the lines inside, which
    /// stand in different places of the order.
    pub fn css(&self, cell: bool) -> (Vec<String>, Vec<String>) {
        let [top, .., inside_h, inside_v] = &self.0;
        let same = top.is_some() && self.0[1..4].iter().all(|s| s == top);
        let short = same && (cell || inside_h.is_some() && inside_v.is_some());
        let mut round = Vec::new();
        if let (true, Some(line)) = (short, top) {
            round.push(format!("border:{}", line.css()));
        }
        let mut inside = Vec::new();
        for (i, (side, line)) in SIDES.iter().zip(&self.0).enumerate() {
            let Some(line) = line.filter(|l| !short || i > 3 && Some(*l) != *top) else { continue };
            match i {
                0..4 => round.push(format!("{}:{}", side.0, line.css())),
                _ if cell => {}
                _ => inside.push(format!("{}:{}", side.0, line.css())),
            }
        }
        (round, inside)
    }

    pub fn set(&mut self, name: &str, value: &str) -> bool {
        let Some(line) = Line::parse(value) else { return false };
        if name == "border" {
            self.0 = [Some(line); 6];
            return true;
        }
        let side = SIDES.iter().position(|s| s.0 == name);
        if let Some(i) = side {
            self.0[i] = Some(line);
        }
        side.is_some()
    }

    pub fn word(&self, tag: &str, cell: bool, out: &mut String) {
        let sides = if cell { 4 } else { 6 };
        if self.0[..sides].iter().all(Option::is_none) {
            return;
        }
        let _ = write!(out, "<w:{tag}>");
        for i in IN_WORD.into_iter().take(sides) {
            let Some(line) = self.0[i] else { continue };
            let word = KINDS.iter().find(|k| k.0 == line.kind).map_or("nil", |k| k.1);
            let _ = write!(out, "<w:{} w:val=\"{word}\"", SIDES[i].1);
            if word != "nil" {
                let (sz, colour) = (line.eighths, Hex(line.colour));
                let _ = write!(out, " w:sz=\"{sz}\" w:space=\"0\" w:color=\"{colour}\"");
            }
            out.push_str("/>");
        }
        let _ = write!(out, "</w:{tag}>");
    }
}

impl Line {
    fn css(self) -> String {
        if self.kind == "none" {
            return "none".into();
        }
        let width = format!("{}", f64::from(self.eighths) / 8.0);
        let width = if width.starts_with("0.") { &width[1..] } else { &width };
        match self.colour {
            Some(_) => format!("{width}pt {} #{}", self.kind, Hex(self.colour)),
            None => format!("{width}pt {}", self.kind),
        }
    }

    fn parse(text: &str) -> Option<Self> {
        if text == "none" {
            return Some(Self { kind: "none", eighths: 0, colour: None });
        }
        let mut words = text.split(' ');
        let width: f64 = words.next()?.strip_suffix("pt")?.parse().ok()?;
        let kind = words.next()?;
        let kind = KINDS.iter().find(|k| k.0 == kind)?.0;
        let colour = words.next().and_then(|c| c.strip_prefix('#')).and_then(hex);
        Some(Self { kind, eighths: (width * 8.0).round().clamp(2.0, 96.0) as u16, colour })
    }
}

/// Shading as a plain colour: `Some(None)` says that there is none.
pub fn shading(n: Node, ledger: &Ledger) -> Option<Option<Colour>> {
    let fill = Ledger::look(n, "fill").unwrap_or("auto");
    let colour = hex(fill);
    if colour.is_none() && fill != "auto" {
        return None;
    }
    ledger.value(n, "fill");
    if matches!(Ledger::look(n, "val"), Some("clear" | "nil")) {
        ledger.value(n, "val"); // a pattern stays listed
        ledger.value(n, "color");
    }
    Some(colour)
}

pub fn declared(list: &[String]) -> String {
    let mut out = String::new();
    if !list.is_empty() {
        aim::attribute("style", &list.join(";"), &mut out);
    }
    out
}
