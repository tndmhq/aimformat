//! How text looks: read from Word XML or from declarations, written as either.
use crate::{aim, ledger::Ledger, tables::UNDERLINES};
use roxmltree::Node;
use std::{fmt::Write, sync::Arc};

pub type Colour = [u8; 3];

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct Underline {
    pub kind: &'static str, // the name in `.aim`, or `none`
    pub colour: Option<Colour>,
}

pub const NO_LINE: Underline = Underline { kind: "none", colour: None };
const ONE_LINE: Underline = Underline { kind: "single", colour: None };

/// What is said about text. `None`: nothing is said.
#[derive(Clone, Default, PartialEq, Debug)]
pub struct Look {
    pub font: Option<Arc<str>>,
    pub size: Option<u16>, // half points
    pub bold: Option<bool>,
    pub italic: Option<bool>,
    pub underline: Option<Underline>,
    pub colour: Option<Option<Colour>>, // Some(None): automatic
}

macro_rules! each {
    ($do:ident) => {
        $do!(font);
        $do!(size);
        $do!(bold);
        $do!(italic);
        $do!(underline);
        $do!(colour);
    };
}

impl Look {
    /// The initial values of the format.
    pub fn initial() -> Self {
        Self {
            font: Some("Times New Roman".into()),
            size: Some(20),
            bold: Some(false),
            italic: Some(false),
            underline: Some(NO_LINE),
            colour: Some(None),
        }
    }

    /// What the rule of a heading stands on. Open in the spec (2): the prototype takes the initial
    /// values, not the rule `p`.
    pub fn below_headings(_p: &Self) -> Self {
        Self::initial()
    }

    /// `other` where it says something, else this.
    pub fn under(&self, other: &Self) -> Self {
        let mut out = other.clone();
        macro_rules! fill {
            ($f:ident) => {
                if out.$f.is_none() {
                    out.$f.clone_from(&self.$f);
                }
            };
        }
        each!(fill);
        out
    }

    /// What this says otherwise than `base`.
    pub fn without(&self, base: &Self) -> Self {
        let mut out = self.clone();
        macro_rules! drop {
            ($f:ident) => {
                if out.$f == base.$f {
                    out.$f = None;
                }
            };
        }
        each!(drop);
        out
    }

    /// Word turns bold and italic round when a paragraph style and a character style both set
    /// them (ECMA-376, part 1, 17.7.3); everything else just wins.
    pub fn styled(&self, character: &Self, defaults: &Self) -> Self {
        let mut out = self.under(character);
        let toggle = |all: Option<bool>, p: Option<bool>, c: Option<bool>| {
            Some(all == Some(true) || (p == Some(true)) != (c == Some(true)))
        };
        out.bold = toggle(defaults.bold, self.bold, character.bold);
        out.italic = toggle(defaults.italic, self.italic, character.italic);
        out
    }

    // ------------------------------------------------------------------ Word

    /// One property of `w:rPr`. What does not fit stays unmarked, and so is listed.
    pub fn read(&mut self, n: Node, ledger: &Ledger, theme: &[Option<Arc<str>>; 2]) {
        let val = Ledger::look(n, "val");
        match n.tag_name().name() {
            "b" => self.bold = Some(on(n, ledger)),
            "i" => self.italic = Some(on(n, ledger)),
            "sz" => {
                if let Some(size) =
                    val.and_then(|v| v.parse().ok()).filter(|s| (2..=3276).contains(s))
                {
                    ledger.value(n, "val");
                    self.size = Some(size);
                }
            }
            "color" => {
                let colour = match val {
                    Some("auto") => Some(None),
                    other => other.and_then(hex).map(Some),
                };
                if colour.is_some() {
                    ledger.value(n, "val");
                    self.colour = colour;
                }
            }
            "u" => {
                let kind = UNDERLINES.iter().find(|(_, word)| Some(*word) == val).map(|u| u.0);
                if let Some(kind) = kind.or((val == Some("none")).then_some("none")) {
                    ledger.value(n, "val");
                    let colour = Ledger::look(n, "color");
                    if colour == Some("auto") || colour.and_then(hex).is_some() {
                        ledger.value(n, "color");
                    }
                    self.underline = Some(Underline { kind, colour: colour.and_then(hex) });
                }
            }
            "rFonts" => {
                let mut fonts = [None, None];
                for (font, key) in fonts.iter_mut().zip(["ascii", "hAnsi"]) {
                    let named = Ledger::look(n, &format!("{key}Theme"));
                    let major = usize::from(named.is_some_and(|t| t.starts_with("major")));
                    *font = match named.and_then(|_| theme[major].clone()) {
                        Some(name) => Some((name, format!("{key}Theme"))),
                        None => Ledger::look(n, key).map(|name| (name.into(), key.to_owned())),
                    };
                }
                let [Some((name, key)), other] = fonts else { return };
                if name.is_empty() || name.chars().any(|c| c < ' ') {
                    return;
                }
                ledger.value(n, &key);
                if let Some((_, key)) = other.filter(|o| o.0 == name) {
                    ledger.value(n, &key);
                }
                self.font = Some(name);
            }
            _ => {}
        }
    }

    /// `w:rPr` with this in it, in the order of the schema; nothing when nothing is said.
    pub fn word(&self, style: Option<&str>, out: &mut String) {
        let start = out.len();
        out.push_str("<w:rPr>");
        let empty = out.len();
        if let Some(id) = style {
            let _ = write!(out, "<w:rStyle w:val=\"{}\"/>", aim::Xml(id));
        }
        if let Some(font) = &self.font {
            let f = aim::Xml(font);
            let _ = write!(out, "<w:rFonts w:ascii=\"{f}\" w:hAnsi=\"{f}\"/>");
        }
        for (tag, value) in [("b", self.bold), ("i", self.italic)] {
            match value {
                Some(true) => drop(write!(out, "<w:{tag}/>")),
                Some(false) => drop(write!(out, "<w:{tag} w:val=\"0\"/>")),
                None => {}
            }
        }
        if let Some(colour) = self.colour {
            let _ = write!(out, "<w:color w:val=\"{}\"/>", Hex(colour));
        }
        if let Some(size) = self.size {
            let _ = write!(out, "<w:sz w:val=\"{size}\"/>");
        }
        if let Some(u) = self.underline {
            let word = UNDERLINES.iter().find(|(aim, _)| *aim == u.kind).map_or("none", |u| u.1);
            let _ = write!(out, "<w:u w:val=\"{word}\"");
            if u.colour.is_some() {
                let _ = write!(out, " w:color=\"{}\"", Hex(u.colour));
            }
            out.push_str("/>");
        }
        if out.len() == empty {
            out.truncate(start);
        } else {
            out.push_str("</w:rPr>");
        }
    }

    // ------------------------------------------------------------------ .aim

    /// One declaration. False when it is none of these.
    pub fn set(&mut self, name: &str, value: &str) -> bool {
        match (name, value) {
            ("font-family", v) => self.font = Some(aim::unquote(v).into()),
            ("font-size", v) => match points(v) {
                Some(twips) if twips > 0 => self.size = Some((twips / 10) as u16),
                _ => return false,
            },
            ("font-weight", "bold" | "normal") => self.bold = Some(value == "bold"),
            ("font-style", "italic" | "normal") => self.italic = Some(value == "italic"),
            ("color", "canvastext") => self.colour = Some(None),
            ("color", v) => match v.strip_prefix('#').and_then(hex) {
                Some(c) => self.colour = Some(Some(c)),
                None => return false,
            },
            ("text-decoration", "none") => self.underline = Some(NO_LINE),
            ("text-decoration", "underline") => self.underline = Some(ONE_LINE),
            ("text-decoration", "underline line-through") => {
                self.underline = Some(ONE_LINE);
                return false; // the strike is not carried yet
            }
            ("--underline", v) => {
                let (kind, colour) = v.split_once(' ').unwrap_or((v, ""));
                let known = UNDERLINES.iter().map(|u| u.0).chain(["none"]).find(|k| *k == kind);
                let Some(kind) = known else { return false };
                let colour = colour.strip_prefix('#').and_then(hex);
                self.underline = Some(Underline { kind, colour });
            }
            _ => return false,
        }
        true
    }

    /// Declarations in the order of the registry. `under` is the underline they stand on.
    /// Open in the spec (3): which of the two properties ends it.
    pub fn css(&self, under: Option<Underline>, out: &mut Vec<String>) {
        if let Some(font) = &self.font {
            out.push(format!("font-family:{}", aim::family(font)));
        }
        if let Some(size) = self.size {
            out.push(format!("font-size:{}", Points(i64::from(size) * 10)));
        }
        if let Some(bold) = self.bold {
            out.push(format!("font-weight:{}", if bold { "bold" } else { "normal" }));
        }
        if let Some(italic) = self.italic {
            out.push(format!("font-style:{}", if italic { "italic" } else { "normal" }));
        }
        match self.underline {
            Some(ONE_LINE) => out.push("text-decoration:underline".into()),
            Some(NO_LINE) if under.is_none_or(|u| u == ONE_LINE) => {
                out.push("text-decoration:none".into());
            }
            Some(Underline { kind, colour: None }) => out.push(format!("--underline:{kind}")),
            Some(Underline { kind, colour }) => {
                out.push(format!("--underline:{kind} #{}", Hex(colour)));
            }
            None => {}
        }
        match self.colour {
            Some(None) => out.push("color:canvastext".into()),
            Some(c) => out.push(format!("color:#{}", Hex(c))),
            None => {}
        }
    }

    pub fn one_line(&self) -> bool {
        self.underline == Some(ONE_LINE)
    }
}

/// A switch of Word: there without a value means on.
fn on(n: Node, ledger: &Ledger) -> bool {
    ledger.take(n);
    !matches!(ledger.value(n, "val"), Some("0" | "false" | "off" | "none"))
}

pub fn hex(text: &str) -> Option<Colour> {
    if text.len() != 6 || !text.bytes().all(|b| b.is_ascii_hexdigit()) {
        return None;
    }
    let n = u32::from_str_radix(text, 16).ok()?;
    Some([(n >> 16) as u8, (n >> 8) as u8, n as u8])
}

pub struct Hex(pub Option<Colour>);

impl std::fmt::Display for Hex {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self.0 {
            Some([r, g, b]) => write!(f, "{r:02x}{g:02x}{b:02x}"),
            None => f.write_str("auto"),
        }
    }
}

/// Twentieths of a point, written in points: `.5pt`, `10.05pt`, `0`.
pub struct Points(pub i64);

impl std::fmt::Display for Points {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        hundredths(f, self.0 * 5, "pt")
    }
}

pub fn hundredths(f: &mut std::fmt::Formatter<'_>, n: i64, unit: &str) -> std::fmt::Result {
    if n == 0 {
        return f.write_str("0");
    }
    let (sign, n) = (if n < 0 { "-" } else { "" }, n.abs());
    f.write_str(sign)?;
    if n >= 100 {
        write!(f, "{}", n / 100)?;
    }
    match n % 100 {
        0 => {}
        r if r % 10 == 0 => write!(f, ".{}", r / 10)?,
        r => write!(f, ".{r:02}")?,
    }
    f.write_str(unit)
}

/// `10.05pt` in twentieths of a point.
pub fn points(text: &str) -> Option<i64> {
    let number = if text == "0" { text } else { text.strip_suffix("pt")? };
    let value: f64 = number.parse().ok().filter(|v: &f64| v.abs() < 100_000.0)?;
    Some((value * 20.0).round() as i64)
}
