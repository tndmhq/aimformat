//! Word XML to `.aim`.
use crate::{
    Error, Result, aim, fail,
    ledger::{Evidence, Ledger, Report},
    look::{Hex, Look, Points, Underline},
    package::{Package, sha256},
    source,
    table::{Borders, declared, shading},
    tables::{BUILT_IN, NOTE, POLICY, RESERVED},
};
use roxmltree::{Document, Node};
use std::{
    cell::RefCell,
    collections::{BTreeSet, HashMap, HashSet},
    fmt::Write,
    sync::Arc,
};

const TRANSITIONAL: &str = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
const STRICT: &str = "http://purl.oclc.org/ooxml/wordprocessingml/main";
const MOST_COLUMNS: usize = 63;
const MOST_STYLES: usize = 4096;

pub(crate) fn ours(n: Node) -> bool {
    n.is_element() && n.tag_name().namespace().is_some_and(|ns| ns == TRANSITIONAL || ns == STRICT)
}

fn kids<'a, 'i: 'a>(n: Node<'a, 'i>) -> impl Iterator<Item = (Node<'a, 'i>, &'a str)> {
    n.children().filter(|k| ours(*k)).map(|k| (k, k.tag_name().name()))
}

fn kid<'a, 'i: 'a>(n: Node<'a, 'i>, name: &str) -> Option<Node<'a, 'i>> {
    kids(n).find(|k| k.1 == name).map(|k| k.0)
}

/// Things that hold others and are not in `.aim` here: what is inside is read, the thing itself
/// is listed. The text shows the state before pending changes (spec, 11.1), so a deletion is
/// opened and an insertion is not.
const OPENED: [&str; 9] = [
    "sdt",
    "sdtContent",
    "customXml",
    "smartTag",
    "hyperlink",
    "fldSimple",
    "del",
    "moveFrom",
    "bdo",
];

// ------------------------------------------------------------------ styles

#[derive(Clone, Copy, PartialEq, Debug)]
enum Kind {
    Paragraph,
    Character,
    Table,
}

#[derive(Debug)]
struct Style {
    evidence: Evidence,
    kind: Kind,
    name: String,
    based: Option<usize>,
    /// What it says with all it is based on; for a paragraph style also the document defaults.
    look: Look,
    transform: Look,
    borders: Borders,
    outline: Option<u8>, // 1 to 9
    /// Word's default of its kind: `p`, or a style that says nothing and has no class.
    default: bool,
    element: &'static str,
    class: String,
}

/// The styles of a Word file, ready to turn its blocks into `.aim`.
#[derive(Debug, Default)]
pub struct Styles {
    defaults: Look,
    default_evidence: Evidence,
    list: Vec<Style>,
    ids: HashMap<String, usize>,
    normal: Option<usize>,
    default_table: Option<usize>,
    plain: Look, // what an element without a class looks like
    theme: [Option<Arc<str>>; 2],
    block_context: Option<(String, Option<String>)>,
}

impl Styles {
    /// From `styles.xml` and `theme1.xml`, as text.
    pub fn new(styles: &str, theme: Option<&str>) -> Result<Self> {
        if styles.len() > 16 << 20 || theme.is_some_and(|s| s.len() > 16 << 20) {
            return fail("WORD_STYLE_LIMIT: stylesheet or theme exceeds the size limit");
        }
        let doc = Document::parse(styles)?;
        let mut result = Self::read(&doc, &Ledger::of(&doc)?, theme, &HashSet::new())?;
        result.block_context = Some((styles.to_owned(), theme.map(str::to_owned)));
        Ok(result)
    }

    pub(crate) fn in_document(styles: &str, document: &Document) -> Result<Self> {
        let sheet = Document::parse(styles)?;
        let ledger = Ledger::of(&sheet)?;
        let named = document
            .descendants()
            .filter(|n| matches!(n.tag_name().name(), "pStyle" | "rStyle" | "tblStyle"))
            .filter_map(|n| Ledger::look(n, "val"))
            .collect();
        Self::read(&sheet, &ledger, None, &named)
    }

    /// `named`: the ids that the document uses, whose classes are chosen first.
    fn read(
        doc: &Document,
        ledger: &Ledger,
        theme: Option<&str>,
        named: &HashSet<&str>,
    ) -> Result<Self> {
        let mut out = Self { theme: theme_fonts(theme)?, ..Self::default() };
        let root = doc.root_element();
        ledger.take(root);
        let run = |out: &Self, holder: Node, evidence: &mut Evidence| {
            let mut look = Look::default();
            if let Some(properties) = kid(holder, "rPr") {
                evidence.take(properties);
                kids(properties).for_each(|k| look.read(k.0, evidence, &out.theme));
            }
            look
        };
        if let Some(d) = kid(root, "docDefaults") {
            let mut evidence = Evidence::default();
            evidence.take(d);
            if let Some(d) = kid(d, "rPrDefault") {
                evidence.take(d);
                out.defaults = run(&out, d, &mut evidence);
            }
            out.default_evidence = evidence;
        }
        let mut based = Vec::new();
        for (n, _) in kids(root).filter(|k| k.1 == "style") {
            if out.list.len() >= MOST_STYLES {
                return fail("WORD_STYLE_LIMIT: too many styles");
            }
            let mut evidence = Evidence::default();
            let kind = match Ledger::look(n, "type") {
                Some("paragraph") | None => Kind::Paragraph,
                Some("character") => Kind::Character,
                Some("table") => Kind::Table,
                _ => continue, // numbering styles
            };
            let Some(id) = Ledger::look(n, "styleId") else { continue };
            evidence.carried_attribute(n, "styleId");
            evidence.carried_attribute(n, "type");
            let name = kid(n, "name").and_then(|k| {
                let name = Ledger::look(k, "val")?;
                if name.chars().any(|c| aim::forbidden(c) || matches!(c, '\t' | '\n')) {
                    return None;
                }
                evidence.carried_attribute(k, "val");
                Some(name)
            });
            let level = kid(n, "pPr").and_then(|p| {
                let level = kid(p, "outlineLvl")?;
                evidence.take(p);
                let value = Ledger::look(level, "val")?.parse::<u8>().ok().filter(|&l| l < 9)?;
                evidence.carried_attribute(level, "val");
                Some(value)
            });
            let borders = kid(n, "tblPr").filter(|_| kind == Kind::Table).and_then(|p| {
                let borders = kid(p, "tblBorders")?;
                evidence.take(p);
                Some(Borders::read(borders, &mut evidence, false))
            });
            let default = matches!(Ledger::look(n, "default"), Some("1" | "true" | "on"));
            if default {
                evidence.carried_attribute(n, "default");
                match kind {
                    Kind::Paragraph => out.normal = Some(out.list.len()),
                    Kind::Table => out.default_table = Some(out.list.len()),
                    Kind::Character => {}
                }
            }
            based.push(kid(n, "basedOn"));
            out.ids.entry(id.to_owned()).or_insert(out.list.len());
            let look = run(&out, n, &mut evidence);
            out.list.push(Style {
                evidence,
                kind,
                name: name.unwrap_or(id).to_owned(),
                based: None,
                look,
                transform: Look::default(),
                borders: borders.unwrap_or_default(),
                outline: level.map(|l| l + 1),
                element: "p",
                default,
                class: String::new(),
            });
        }
        for (i, name) in based.into_iter().enumerate() {
            let parent = name.and_then(|n| out.ids.get(Ledger::look(n, "val")?)).copied();
            out.list[i].based = parent.filter(|p| out.list[*p].kind == out.list[i].kind);
            if let (Some(name), Some(_)) = (name, out.list[i].based) {
                out.list[i].evidence.carried_attribute(name, "val"); // else it names nothing, and is listed
            }
        }
        out.settle(named)?;
        Ok(out)
    }

    /// Follow what each style is based on, and find its class and element.
    fn settle(&mut self, named: &HashSet<&str>) -> Result<()> {
        let mut in_use: HashSet<usize> =
            named.iter().filter_map(|id| self.ids.get(*id)).copied().collect();
        let mut chains = Vec::new();
        for i in 0..self.list.len() {
            let mut chain = vec![i];
            while let Some(parent) = chain.last().and_then(|l| self.list[*l].based) {
                if chain.contains(&parent) {
                    return fail("WORD_STYLE_CYCLE: cyclic style inheritance");
                }
                if chain.len() == aim::DEEPEST {
                    return fail("WORD_STYLE_LIMIT: style chain too deep");
                }
                chain.push(parent);
            }
            if in_use.contains(&i) {
                in_use.extend(&chain);
            }
            let mut own = (Look::default(), Borders::default(), None);
            for s in chain.iter().rev().map(|s| &self.list[*s]) {
                own = (own.0.styled(&s.look), own.1.under(&s.borders), s.outline.or(own.2));
            }
            chains.push(own);
        }
        let base = Look::initial().under(&self.defaults);
        let mut classes: HashSet<String> = HashSet::new();
        let mut chains: Vec<_> = chains.into_iter().enumerate().collect();
        chains.sort_by_key(|(i, _)| !in_use.contains(i));
        for (i, (look, borders, outline)) in chains {
            let s = &mut self.list[i];
            let heading = s.name.to_lowercase().strip_prefix("heading ").and_then(level);
            s.transform = look.clone();
            s.look = if s.kind == Kind::Paragraph {
                // The folded style holds the parity of the chain. Apply it to the defaults.
                base.styled(&look)
            } else {
                let mut look = look;
                look.bold = look.bold.filter(|&on| on);
                look.italic = look.italic.filter(|&on| on);
                look
            };
            s.borders = borders;
            s.outline = outline.or(heading).filter(|l| (1..=9).contains(l));
            if s.kind == Kind::Paragraph && self.normal != Some(i) {
                s.element =
                    HEADINGS.get(heading.or(s.outline).unwrap_or(9) as usize - 1).unwrap_or(&"p");
                if heading.is_some_and(|h| h <= 6) {
                    continue; // the plain `h1` to `h6`
                }
            } else if s.default && s.kind != Kind::Table {
                continue;
            }
            let base = class_for(&s.name);
            let mut n = usize::from(RESERVED.contains(&&*base)) + 1;
            s.class = if n == 1 { base.clone() } else { format!("{base}-{n}") };
            while !classes.insert(s.class.clone()) {
                n += 1;
                s.class = format!("{base}-{n}");
            }
        }
        self.plain = self.normal.map_or(base, |n| self.list[n].look.clone());
        Ok(())
    }

    fn find(&self, id: Option<&str>, kind: Kind) -> Option<usize> {
        let i = *self.ids.get(id?)?;
        (self.list[i].kind == kind).then_some(i)
    }

    /// The style of a plain `h1` to `h6` or `p`.
    fn element(&self, name: &str) -> Option<usize> {
        let plain = |s: &Style| s.class.is_empty() && s.element == name;
        if name == "p" { self.normal } else { self.list.iter().position(plain) }
    }

    /// The rules for the styles in use, and which styles they are.
    fn rules(&self, used: &BTreeSet<usize>) -> (String, BTreeSet<usize>) {
        let mut all: BTreeSet<usize> = self.normal.into_iter().collect();
        let mut open: Vec<usize> = used.iter().copied().collect();
        while let Some(i) = open.pop() {
            // Word's own defaults of the other kinds have no rule
            if all.insert(i) {
                let written = |p: &usize| !self.list[*p].class.is_empty() || !self.list[*p].default;
                open.extend(self.list[i].based.filter(written));
                open.extend(self.element(self.list[i].element));
            }
        }
        let mut ranked: Vec<(u8, &str, usize)> = Vec::new();
        for &i in &all {
            let s = &self.list[i];
            ranked.push(match (s.kind, s.class.is_empty()) {
                (Kind::Paragraph, true) if self.normal == Some(i) => (0, "", i),
                (Kind::Paragraph, true) => (1, s.element, i),
                (Kind::Paragraph, false) => (2, "", i),
                (Kind::Character, _) => (3, "", i),
                (Kind::Table, _) => (4, "", i),
            });
        }
        ranked.sort_unstable();
        let mut out = String::new();
        if self.normal.is_none() {
            let mut said = Vec::new();
            self.plain.without(&Look::initial()).css(None, &mut said);
            if !said.is_empty() {
                let _ = writeln!(out, "p{{{}}}", said.join(";"));
            }
        }
        for (rank, _, i) in ranked {
            self.rule(rank, i, &mut out);
        }
        if out.is_empty() {
            // Open in the spec (7): the checker wants a blank line in a style block without
            // rules, the text (4.1) has none. So the file states one initial value.
            out.push_str("p{font-size:10pt}\n");
        }
        (out, all)
    }

    fn rule(&self, rank: u8, i: usize, out: &mut String) {
        let (s, initial) = (&self.list[i], Look::initial());
        let mut said = Vec::new();
        if rank > 1 && name_for(&s.class) != s.name {
            said.push(format!("--name:{}", aim::string(&s.name)));
        }
        if rank == 3 {
            said.push("--on:text".into());
        }
        // Left out: the element, or for the other kinds Word's own default style.
        let parent = match s.based.map(|b| &self.list[b]) {
            None => "none",
            Some(p) if p.default && p.kind == Kind::Character => s.element,
            Some(p) if p.class.is_empty() => p.element,
            Some(p) => &p.class,
        };
        if rank > 1 && parent != s.element {
            said.push(format!("--based-on:{parent}"));
        }
        if rank == 4 {
            let (round, inside) = s.borders.css(false);
            let table = self.table_css(&s.look);
            table.css(self.plain.underline, &mut said);
            said.extend(round.into_iter().chain(inside));
            let _ = writeln!(out, "@table {}{{\nall{{{}}}\n}}", s.class, said.join(";"));
            return;
        }
        let base = match rank {
            0 => initial,
            1 => Look::below_headings(&self.plain),
            2 if s.element == "p" => self.plain.clone(),
            2 => self.element(s.element).map_or(initial, |e| self.list[e].look.clone()),
            _ => Look::default(),
        };
        s.look.without(&base).css(base.underline, &mut said);
        let own = if rank == 1 { level(&s.element[1..]) } else { None };
        if let Some(l) = s.outline.filter(|l| Some(*l) != own) {
            said.push(format!("--outline:{l}"));
        }
        if rank == 2 && said.is_empty() {
            // Open in the spec (1): the checker takes a class with an empty rule for one without
            // a rule (V005), so a style that is like its element repeats its font size.
            Look { size: s.look.size, ..Look::default() }.css(None, &mut said);
        }
        match rank {
            0 | 1 if said.is_empty() => {}
            0 => drop(writeln!(out, "p{{{}}}", said.join(";"))),
            1 => drop(writeln!(out, "{}{{{}}}", s.element, said.join(";"))),
            _ => drop(writeln!(out, ".{}{{{}}}", s.class, said.join(";"))),
        }
    }

    fn table_css(&self, table: &Look) -> Look {
        let mut look = self.plain.styled(table).without(&self.plain);
        if let Some(normal) = self.normal.map(|n| &self.list[n].transform) {
            if normal.font.is_some() {
                look.font = None;
            }
            if normal.size.is_some() {
                look.size = None;
            }
            if normal.colour.is_some() {
                look.colour = None;
            }
            if normal.underline.is_some() {
                look.underline = None;
            }
        }
        look
    }

    pub(crate) fn original_ids(&self) -> Vec<(String, String)> {
        self.ids
            .iter()
            .filter(|(_, index)| {
                let s = &self.list[**index];
                s.kind == Kind::Paragraph || !s.class.is_empty()
            })
            .map(|(id, index)| {
                let style = &self.list[*index];
                let generated = if !style.class.is_empty() {
                    style.class.clone()
                } else if style.element == "p" {
                    "Normal".into()
                } else {
                    format!("Heading{}", &style.element[1..])
                };
                (generated, id.clone())
            })
            .collect()
    }

    /// One block of Word XML, `<w:p>…</w:p>` or `<w:tbl>…</w:tbl>`, as the lines of a `.aim`
    /// block with this id. The usual prefixes need no declaration.
    pub fn block(&self, xml: &str, id: &str) -> Result<(String, Report)> {
        self.block_with_check(xml, id, true)
    }

    /// Disable the round-trip check for an interactive block conversion.
    /// Whole-file import always checks.
    pub fn block_with_check(&self, xml: &str, id: &str, check: bool) -> Result<(String, Report)> {
        if xml.len() > 16 << 20 {
            return fail("WORD_BLOCK_LIMIT: block exceeds the size limit");
        }
        let whole = format!(
            "<w:body xmlns:w=\"{TRANSITIONAL}\" xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\">{xml}</w:body>"
        );
        let doc = Document::parse(&whole)?;
        let (ledger, mut report) = (Ledger::of(&doc)?, Report::default());
        ledger.take(doc.root_element());
        let body = Body { styles: self, ledger: &ledger, used: RefCell::default() };
        let mut out = String::new();
        if let Some((n, tag)) = kids(doc.root_element()).next() {
            match tag {
                "p" => body.paragraph(n, None).write(Some(id), &mut out),
                "tbl" => body.table(n, Some(id), &mut out)?,
                _ => return fail(format!("WORD_INPUT: w:{tag} is no block")),
            }
        }
        ledger.close(&doc, "document", &mut report);
        if check {
            let (rules, _) = self.rules(&body.used.borrow());
            let sheet = crate::Sheet::new(&rules)?;
            let (rebuilt, _) = sheet.block(&out)?;
            let (original, theme) = self
                .block_context
                .as_ref()
                .map_or((None, None), |(s, t)| (Some(s.as_str()), t.as_deref()));
            crate::oracle::check_block(
                doc.root_element(),
                original,
                theme,
                &rebuilt,
                &sheet.styles()?,
                &report,
            )?;
        }
        Ok((out, report))
    }
}

const HEADINGS: [&str; 6] = ["h1", "h2", "h3", "h4", "h5", "h6"];

fn level(text: &str) -> Option<u8> {
    text.trim().parse().ok().filter(|l| (1..=9).contains(l))
}

/// The class of a style from its name in Word (spec, 4.3).
fn class_for(name: &str) -> String {
    let lower = name.to_lowercase();
    if let Some((class, _)) = BUILT_IN.iter().find(|(_, word)| word.to_lowercase() == lower) {
        return (*class).to_owned();
    }
    let words = lower.split(|c: char| !c.is_alphanumeric()).filter(|w| !w.is_empty());
    let class = words.collect::<Vec<_>>().join("-");
    if class.starts_with(char::is_alphabetic) {
        class
    } else {
        format!("s-{class}").trim_end_matches('-').into()
    }
}

pub fn name_for(class: &str) -> String {
    if let Some((_, word)) = BUILT_IN.iter().find(|b| b.0 == class) {
        return (*word).to_owned();
    }
    let capital = |w: &str| {
        let mut letters = w.chars();
        letters
            .next()
            .map(char::to_uppercase)
            .into_iter()
            .flatten()
            .chain(letters)
            .collect::<String>()
    };
    class.split('-').map(capital).collect::<Vec<_>>().join(" ")
}

fn theme_fonts(theme: Option<&str>) -> Result<[Option<Arc<str>>; 2]> {
    let Some(theme) = theme else { return Ok([None, None]) };
    let doc = Document::parse(theme)?;
    let font = |which| {
        let holder = doc.descendants().find(|n| n.tag_name().name() == which)?;
        let latin = holder.children().find(|n| n.tag_name().name() == "latin")?;
        latin.attribute("typeface").filter(|t| !t.is_empty()).map(Arc::from)
    };
    Ok([font("minorFont"), font("majorFont")])
}

// ------------------------------------------------------------------ text

const B: u8 = 1;
const I: u8 = 2;
const U: u8 = 4;

/// Text with the same marks: the attributes of its `span`, and `b`, `i`, `u`.
struct Run {
    span: String,
    marks: u8,
    text: String, // escaped
}

struct Paragraph<'s> {
    element: &'static str,
    class: &'s str,
    runs: Vec<Run>,
    direct: String,
}

impl Paragraph<'_> {
    fn plain(&self) -> bool {
        self.element == "p" && self.class.is_empty() && self.direct.is_empty()
    }

    fn write(&self, id: Option<&str>, out: &mut String) {
        let _ = write!(out, "<{}", self.element);
        for (name, value) in [("id", id.unwrap_or_default()), ("class", self.class)] {
            if !value.is_empty() {
                aim::attribute(name, value, out);
            }
        }
        out.push_str(&self.direct);
        out.push('>');
        nest(&self.runs, 0, out);
        let _ = write!(out, "</{}>", self.element);
    }
}

const SPAN: u8 = 8; // beside B, I and U

fn has(run: &Run, mark: u8, first: &Run) -> bool {
    if mark == SPAN {
        !run.span.is_empty() && run.span == first.span
    } else {
        run.marks & mark != 0
    }
}

/// The marks of a text in their one nesting: the one that reaches furthest is outermost, among
/// equals `span`, `b`, `i`, `u` (spec, 6.1).
fn nest(runs: &[Run], open: u8, out: &mut String) {
    let mut at = 0;
    while let Some(first) = runs.get(at) {
        let mut best: Option<(usize, u8)> = None;
        for mark in [SPAN, B, I, U] {
            if open & mark == 0 && has(first, mark, first) {
                let reach = runs[at..].iter().take_while(|r| has(r, mark, first)).count();
                if best.is_none_or(|b| reach > b.0) {
                    best = Some((reach, mark));
                }
            }
        }
        let Some((reach, mark)) = best else {
            out.push_str(&first.text);
            at += 1;
            continue;
        };
        let tag = match mark {
            SPAN => "span",
            B => "b",
            I => "i",
            _ => "u",
        };
        let _ = write!(out, "<{tag}{}>", if mark == SPAN { &first.span } else { "" });
        nest(&runs[at..at + reach], open | mark, out);
        let _ = write!(out, "</{tag}>");
        at += reach;
    }
}

// ------------------------------------------------------------------ blocks

struct Body<'s> {
    styles: &'s Styles,
    ledger: &'s Ledger,
    used: RefCell<BTreeSet<usize>>,
}

struct Cell<'a, 'i> {
    node: Node<'a, 'i>,
    column: usize,
    span: usize,
    merge: Option<bool>, // Some(true): goes on from above
}

impl<'s> Body<'s> {
    /// The members of `n`, those inside opened things too.
    fn members<'a, 'i: 'a>(&self, n: Node<'a, 'i>, out: &mut Vec<(Node<'a, 'i>, &'a str)>) {
        for (k, name) in kids(n) {
            if OPENED.contains(&name) {
                self.ledger.open(k);
                self.members(k, out);
            } else {
                out.push((k, name));
            }
        }
    }

    fn inside<'a, 'i: 'a>(&self, n: Node<'a, 'i>) -> Vec<(Node<'a, 'i>, &'a str)> {
        let mut out = Vec::new();
        self.ledger.take(n);
        self.members(n, &mut out);
        out
    }

    fn paragraph(&self, p: Node, table: Option<&Look>) -> Paragraph<'s> {
        let named = kid(p, "pPr").and_then(|holder| {
            let name = kid(holder, "pStyle")?;
            let found = self.styles.find(Ledger::look(name, "val"), Kind::Paragraph)?;
            self.ledger.take(holder);
            self.ledger.carried_attribute(name, "val");
            Some(found)
        });
        let style = named.or(self.styles.normal);
        self.used.borrow_mut().extend(style);
        let style = style.map(|s| &self.styles.list[s]);
        let look = style.map_or(&self.styles.plain, |s| &s.look);
        let mut aimed = look.clone();
        let mut effective = look.clone();
        if let Some(table) = table {
            let base = Look::initial().under(&self.styles.defaults).styled(table);
            effective = style.map_or_else(|| base.clone(), |s| base.styled(&s.transform));
            aimed = self.styles.plain.under(&self.styles.table_css(table));
            if let Some(s) = style {
                aimed = aimed.under(&s.look.without(&self.styles.plain));
            }
        }
        let mut corrections = Vec::new();
        effective.without(&aimed).css(aimed.underline, &mut corrections);
        let direct = declared(&corrections);
        aimed = effective.clone();
        let mut runs: Vec<Run> = Vec::new();
        for (r, _) in self.inside(p).into_iter().filter(|k| k.1 == "r") {
            let run = self.run(r, &effective, &aimed);
            match runs.last_mut() {
                _ if run.text.is_empty() => {}
                Some(last) if last.span == run.span && last.marks == run.marks => {
                    last.text += &run.text;
                }
                _ => runs.push(run),
            }
        }
        let (element, class) = style.map_or(("p", ""), |s| (s.element, &*s.class));
        Paragraph { element, class, runs, direct }
    }

    fn run(&self, r: Node, paragraph: &Look, aimed: &Look) -> Run {
        let (mut direct, mut style, mut text) = (Look::default(), None, String::new());
        let mut evidence = Evidence::default();
        let mut have_properties = false;
        for (n, name) in self.inside(r) {
            let mut mark = |markup: &str| {
                self.ledger.take(n);
                text.push_str(markup);
            };
            match name {
                "rPr" if have_properties => {}
                "rPr" => {
                    have_properties = true;
                    evidence.take(n);
                    for (k, name) in kids(n) {
                        if name == "rStyle" {
                            style = self.styles.find(Ledger::look(k, "val"), Kind::Character);
                            if style.is_some() {
                                evidence.carried_attribute(k, "val");
                            }
                        } else {
                            direct.read(k, &mut evidence, &self.styles.theme);
                        }
                    }
                }
                "t" | "delText" => {
                    self.ledger.take(n);
                    self.text(n, &mut text);
                }
                "tab" => mark("\t"),
                "cr" => mark("<br>"),
                "noBreakHyphen" => mark("\u{2011}"),
                "softHyphen" => mark("&shy;"),
                "br" => {
                    mark(match (Ledger::look(n, "type"), Ledger::look(n, "clear")) {
                        (Some("page"), _) => "<br class=\"page\">",
                        (Some("column"), _) => "<br class=\"column\">",
                        (_, Some("all")) => "<br class=\"clear\">",
                        _ => "<br>",
                    });
                    if matches!(Ledger::look(n, "type"), Some("page" | "column" | "textWrapping")) {
                        self.ledger.carried_attribute(n, "type");
                    }
                    if Ledger::look(n, "clear") == Some("all") {
                        self.ledger.carried_attribute(n, "clear");
                    }
                }
                _ => {}
            }
        }
        let style = style.filter(|s| !self.styles.list[*s].default);
        let nothing = Look::default();
        let character = style.map_or(&nothing, |s| &self.styles.list[s].look);
        let real = paragraph.styled(character).under(&direct);
        let under = aimed.under(character);
        let mut said = real.without(&under);
        let mut marks = 0;
        for (mark, on) in
            [(B, said.bold == Some(true)), (I, said.italic == Some(true)), (U, said.one_line())]
        {
            if on {
                marks |= mark;
            }
        }
        said.bold = said.bold.filter(|b| !b);
        said.italic = said.italic.filter(|i| !i);
        said.underline = said.underline.filter(|_| marks & U == 0);
        let mut span = String::new();
        if let Some(s) = style {
            if !text.is_empty() {
                self.used.borrow_mut().insert(s);
            }
            aim::attribute("class", &self.styles.list[s].class, &mut span);
        }
        let mut css = Vec::new();
        said.css(under.underline.map(|u| Underline { ..u }), &mut css);
        span += &declared(&css);
        if !text.is_empty() {
            self.ledger.accept(&evidence);
        }
        Run { span, marks, text }
    }

    fn text(&self, t: Node, out: &mut String) {
        let (projected, changed) = projected_text(t);
        for c in changed {
            self.ledger.replaced_character(t, c);
        }
        if t.attribute(("http://www.w3.org/XML/1998/namespace", "space")) == Some("preserve") {
            self.ledger.carried_attribute(t, "space");
        }
        aim::text(&projected, out);
    }

    fn table(&self, table: Node, id: Option<&str>, out: &mut String) -> Result<()> {
        let end = if id.is_some() { "\n" } else { "" };
        let (mut table_style, mut borders, mut css) =
            (self.styles.default_table, Borders::default(), Vec::new());
        let mut evidence = Evidence::default();
        let mut widths: Vec<i64> = Vec::new();
        let mut rows = Vec::new();
        for (n, name) in {
            let mut members = Vec::new();
            self.members(table, &mut members);
            members
        } {
            match name {
                "tblGrid" => {
                    evidence.take(n);
                    for (column, _) in kids(n).filter(|k| k.1 == "gridCol") {
                        evidence.take(column);
                        let width = Ledger::look(column, "w").and_then(twips);
                        if width.is_some() {
                            evidence.carried_attribute(column, "w");
                        }
                        widths.push(width.unwrap_or(0));
                    }
                }
                "tblPr" => {
                    evidence.take(n);
                    for (k, name) in kids(n) {
                        match name {
                            "tblStyle" => {
                                let style = self.styles.find(Ledger::look(k, "val"), Kind::Table);
                                if let Some(s) = style {
                                    evidence.carried_attribute(k, "val");
                                    table_style = Some(s);
                                }
                            }
                            "tblBorders" => borders = Borders::read(k, &mut evidence, false),
                            "tblW" => css.extend(self.width(k, None, &mut evidence)),
                            "tblLayout" => match Ledger::look(k, "type") {
                                Some("fixed") => {
                                    css.push("table-layout:fixed".to_owned());
                                    evidence.carried_attribute(k, "type");
                                }
                                Some("autofit") => evidence.carried_attribute(k, "type"),
                                _ => {}
                            },
                            _ => {}
                        }
                    }
                }
                "tr" => rows.push(n),
                _ => {}
            }
        }
        let (grid, columns) = self.grid(&rows, widths.len(), &mut evidence);
        if columns > MOST_COLUMNS {
            return fail(format!(
                "WORD_INPUT: a table with {columns} columns, more than the {MOST_COLUMNS} of Word"
            ));
        }
        widths.resize(columns, 0);
        self.used.borrow_mut().extend(table_style);
        let table_style = table_style.map(|s| &self.styles.list[s]);
        let class = table_style.map_or("", |s| &s.class);
        let table_look = table_style.map(|s| &s.look);

        let (round, inside) = borders.css(false);
        let css: Vec<String> = round.into_iter().chain(css).chain(inside).collect();
        out.push_str("<table");
        for (name, value) in [("id", id.unwrap_or_default()), ("class", class)] {
            if !value.is_empty() {
                aim::attribute(name, value, out);
            }
        }
        out.push_str(&declared(&css));
        out.push_str("><colgroup>");
        for width in &widths {
            match width {
                1.. => drop(write!(out, "<col style=\"width:{}\">", Points(*width))),
                _ => out.push_str("<col>"),
            }
        }
        let _ = write!(out, "</colgroup>{end}");
        for (y, (before, cells)) in grid.iter().enumerate() {
            let filled = cells.last().map_or(*before, |c| c.column + c.span);
            let mut css = Vec::new();
            for (name, n) in [("before", *before), ("after", columns - filled)] {
                if n > 0 {
                    css.push(format!("--{name}:{n}"));
                }
            }
            let _ = write!(out, "<tr{}>", declared(&css));
            for cell in cells.iter().filter(|c| c.merge != Some(true)) {
                let below = grid[y + 1..].iter().take_while(|(_, row)| {
                    row.iter().any(|c| {
                        c.merge == Some(true) && (c.column, c.span) == (cell.column, cell.span)
                    })
                });
                let tall = if cell.merge.is_some() { below.count() + 1 } else { 1 };
                let wide = widths[cell.column..cell.column + cell.span].iter().sum();
                self.cell(cell, tall, wide, table_look, out)?;
            }
            let _ = write!(out, "</tr>{end}");
        }
        out.push_str("</table>");
        evidence.take(table);
        self.ledger.accept(&evidence);
        Ok(())
    }

    /// The cells of all rows with their columns, and how many columns the table has.
    fn grid<'a, 'i: 'a>(
        &self,
        rows: &[Node<'a, 'i>],
        columns: usize,
        evidence: &mut Evidence,
    ) -> (Vec<(usize, Vec<Cell<'a, 'i>>)>, usize) {
        let mut most = columns;
        let mut out: Vec<(usize, Vec<Cell>)> = Vec::new();
        for row in rows {
            let count = |n: Node, name: &str, evidence: &mut Evidence| {
                kid(n, name)
                    .and_then(|k| {
                        let value = Ledger::look(k, "val")?
                            .parse::<usize>()
                            .ok()
                            .filter(|&n| n <= MOST_COLUMNS)?;
                        evidence.carried_attribute(k, "val");
                        Some(value)
                    })
                    .unwrap_or(0)
            };
            let mut members = Vec::new();
            self.members(*row, &mut members);
            evidence.take(*row);
            let (mut before, mut after) = (0, 0);
            if let Some(p) = kid(*row, "trPr") {
                evidence.take(p);
                (before, after) =
                    (count(p, "gridBefore", evidence), count(p, "gridAfter", evidence));
            }
            let (mut x, mut cells) = (before, Vec::new());
            for (node, _) in members.into_iter().filter(|m| m.1 == "tc") {
                let properties = kid(node, "tcPr");
                let span = properties.map_or(1, |p| count(p, "gridSpan", evidence).max(1));
                let merge = properties.and_then(|p| kid(p, "vMerge")).map(|m| {
                    let on = Ledger::look(m, "val") != Some("restart");
                    // nothing above to go on from: a cell of its own
                    let above = |c: &Cell| c.merge.is_some() && (c.column, c.span) == (x, span);
                    let follows = on && out.last().is_some_and(|(_, row)| row.iter().any(above));
                    if follows || !on {
                        evidence.take(m);
                        evidence.carried_attribute(m, "val");
                    }
                    follows
                });
                if merge == Some(true) {
                    evidence.take(node); // its text, if any, stays listed
                    properties.inspect(|p| evidence.take(*p));
                    for p in kids(node).filter(|k| {
                        k.1 == "p" && k.0.descendants().all(|d| d.tag_name().name() != "t")
                    }) {
                        evidence.take(p.0);
                    }
                }
                cells.push(Cell { node, column: x, span, merge });
                x += span;
            }
            most = most.max(x + after);
            out.push((before, cells));
        }
        (out, most)
    }

    fn cell(
        &self,
        cell: &Cell,
        tall: usize,
        wide: i64,
        table: Option<&Look>,
        out: &mut String,
    ) -> Result<()> {
        let mut css = Vec::new();
        let mut evidence = Evidence::default();
        let mut blocks = Vec::new(); // the lines of a table, or a paragraph
        let mut bare = false; // whether the last one is a paragraph with nothing at all in it
        for (n, name) in {
            let mut members = Vec::new();
            self.members(cell.node, &mut members);
            members
        } {
            match name {
                "tcPr" => {
                    evidence.take(n);
                    if let Some(shade) = kid(n, "shd").and_then(|s| shading(s, &mut evidence)) {
                        css.extend(shade.map(|c| format!("background:#{}", Hex(Some(c)))));
                    }
                    if let Some(b) = kid(n, "tcBorders") {
                        css.extend(Borders::read(b, &mut evidence, true).css(true).0);
                    }
                    css.extend(
                        kid(n, "tcW").and_then(|w| self.width(w, Some(wide), &mut evidence)),
                    );
                }
                "p" => {
                    blocks.push(Ok(self.paragraph(n, table)));
                    bare = !n.children().any(|k| k.is_element());
                }
                "tbl" => {
                    let mut inner = String::new();
                    self.table(n, None, &mut inner)?;
                    blocks.push(Err(inner));
                }
                _ => {}
            }
        }
        // Word wants a paragraph after a table that ends a cell. One without a style, a look, a
        // mark or a place in it says nothing and is left out; an export puts it back.
        if bare && matches!(&blocks[..], [.., Err(_), Ok(_)]) {
            blocks.pop();
        }
        out.push_str("<td");
        out.push_str(&declared(&css));
        for (name, n) in [("colspan", cell.span), ("rowspan", tall)] {
            if n > 1 {
                let _ = write!(out, " {name}=\"{n}\"");
            }
        }
        out.push('>');
        match &blocks[..] {
            [Ok(p)] if p.plain() => nest(&p.runs, 0, out),
            all => all.iter().for_each(|b| match b {
                Ok(p) => p.write(None, out),
                Err(table) => out.push_str(table),
            }),
        }
        out.push_str("</td>");
        evidence.take(cell.node);
        self.ledger.accept(&evidence);
        Ok(())
    }

    /// `w:tblW` or `w:tcW`; nothing when it says no more than the columns do.
    fn width(&self, n: Node, columns: Option<i64>, evidence: &mut Evidence) -> Option<String> {
        let raw = Ledger::look(n, "w").unwrap_or("0");
        let (kind, value) = match raw.strip_suffix('%') {
            Some(percent) => (
                "pct",
                percent.parse::<f64>().ok().and_then(|p| {
                    let scaled = p * 50.0;
                    (scaled.is_finite() && (scaled - scaled.round()).abs() < 1e-8)
                        .then_some(scaled.round() as i64)
                }),
            ),
            None => (Ledger::look(n, "type").unwrap_or("dxa"), twips(raw)),
        };
        let said = match (kind, value) {
            ("auto" | "nil", _) | (_, Some(0)) => None,
            ("dxa", Some(w)) if Some(w) == columns => None,
            ("dxa", Some(w @ 1..)) => Some(format!("width:{}", Points(w))),
            // AIM's width grammar allows tenths of a percent. A finer Word
            // value stays in the package and is listed as unrepresented.
            ("pct", Some(w @ 5..50_000)) if w % 5 == 0 => {
                Some(format!("width:{}%", Points(w / 5 * 2).to_string().trim_end_matches("pt")))
            }
            _ => return None, // stays listed
        };
        evidence.carried_attribute(n, "w");
        evidence.carried_attribute(n, "type");
        said
    }
}

pub fn projected_text(node: Node) -> (String, Vec<char>) {
    let raw: String = node.children().filter(|c| c.is_text()).filter_map(|c| c.text()).collect();
    let xml = "http://www.w3.org/XML/1998/namespace";
    let raw = if node.attribute((xml, "space")) == Some("preserve") {
        &raw
    } else {
        raw.trim_matches([' ', '\t', '\n', '\r'])
    };
    let changed = raw.chars().filter(|&c| matches!(c, '\n' | '\r') || aim::forbidden(c)).collect();
    (raw.replace(['\n', '\r'], " ").replace(aim::forbidden, ""), changed)
}

fn unfolded<'a, 'i: 'a>(holder: Node<'a, 'i>, out: &mut Vec<Node<'a, 'i>>) {
    for (child, name) in kids(holder) {
        if OPENED.contains(&name) {
            unfolded(child, out);
        } else {
            out.push(child);
        }
    }
}

pub fn original_blocks<'a, 'i: 'a>(doc: &'a Document<'i>) -> Vec<(&'a str, Node<'a, 'i>)> {
    let mut result = Vec::new();
    if let Some(body) = kid(doc.root_element(), "body") {
        unfolded(body, &mut result);
    }
    result
        .into_iter()
        .filter_map(|n| match n.tag_name().name() {
            tag @ ("p" | "tbl") => Some((tag, n)),
            _ => None,
        })
        .collect()
}

pub fn word_text_nodes<'a, 'i: 'a>(p: Node<'a, 'i>) -> Vec<Node<'a, 'i>> {
    let mut runs = Vec::new();
    unfolded(p, &mut runs);
    let mut text = Vec::new();
    for r in runs.into_iter().filter(|n| n.tag_name().name() == "r") {
        unfolded(r, &mut text);
    }
    text.retain(|n| {
        matches!(
            n.tag_name().name(),
            "t" | "delText" | "tab" | "softHyphen" | "noBreakHyphen" | "br" | "cr"
        )
    });
    text
}

pub fn table_paragraphs<'a, 'i: 'a>(table: Node<'a, 'i>, out: &mut Vec<Node<'a, 'i>>) {
    let mut rows = Vec::new();
    unfolded(table, &mut rows);
    for row in rows.into_iter().filter(|n| n.has_tag_name("tr")) {
        let mut cells = Vec::new();
        unfolded(row, &mut cells);
        for c in cells.into_iter().filter(|n| n.has_tag_name("tc")) {
            let continued = kid(c, "tcPr")
                .and_then(|p| kid(p, "vMerge"))
                .is_some_and(|m| Ledger::look(m, "val") != Some("restart"));
            if continued {
                continue;
            }
            let mut blocks = Vec::new();
            unfolded(c, &mut blocks);
            blocks.retain(|b| matches!(b.tag_name().name(), "tbl" | "p"));
            if matches!(&blocks[..], [.., prev, last] if prev.has_tag_name("tbl") && last.has_tag_name("p") && !last.children().any(|n| n.is_element()))
            {
                blocks.pop();
            }
            for b in blocks {
                if b.has_tag_name("p") {
                    out.push(b);
                } else {
                    table_paragraphs(b, out);
                }
            }
        }
    }
}

/// Twentieths of a point; a few programs write a fraction.
fn twips(text: &str) -> Option<i64> {
    let n: f64 = text.parse().ok()?;
    (n.abs() < 2_000_000.0).then_some(n.round() as i64)
}

// ------------------------------------------------------------------ the file

/// Ids for the blocks of an imported file. The n-th comes from the SHA-256 of the file's own
/// SHA-256 and n, so that one file gets the same ones everywhere. One that is taken is passed over.
struct Ids {
    file: String,
    n: usize,
    given: HashSet<String>,
}

impl Ids {
    fn of(file: &[u8]) -> Self {
        let mut hex = String::new();
        for byte in sha256(file) {
            let _ = write!(hex, "{byte:02x}");
        }
        Self { file: hex, n: 0, given: HashSet::from(["main".to_owned()]) }
    }

    fn next(&mut self) -> String {
        const SIGNS: &[u8; 36] = b"abcdefghijklmnopqrstuvwxyz0123456789";
        loop {
            self.n += 1;
            let hash = sha256(format!("{} {}", self.file, self.n).as_bytes());
            let sign =
                |i: usize| char::from(SIGNS[usize::from(hash[i]) % if i == 0 { 26 } else { 36 }]);
            let length = if self.given.len() < 100_000 { 4 } else { 5 };
            let id: String = (0..length).map(sign).collect();
            if self.given.insert(id.clone()) {
                return id;
            }
        }
    }
}

/// A Word file as a `.aim` document, and what became of everything in it.
pub fn import(data: &[u8]) -> Result<(String, Report)> {
    let package = Package::open(data)?;
    let mut report = Report::default();
    for part in package.parts().iter().filter(|p| !p.name.ends_with('/')) {
        report.parts.insert(part.name.clone(), "not read");
    }
    let mut part = |name: &str, state| -> Result<Option<String>> {
        let text = package.text(name)?;
        if text.is_some() {
            report.parts.insert(name.to_owned(), state);
        }
        Ok(text)
    };
    let start = part("_rels/.rels", "for finding parts")?;
    let main = match &start {
        Some(rels) => target(rels, "/officeDocument", "")?,
        None => None,
    };
    let Some(main) = main else { return fail("WORD_INPUT: no Word document in the package") };
    let Some(body) = part(&main, "read")? else {
        return fail(format!("WORD_INPUT: {main} is missing"));
    };
    let (folder, file) = main.rsplit_once('/').unwrap_or(("", &main));
    let rels_path = if folder.is_empty() {
        format!("_rels/{file}.rels")
    } else {
        format!("{folder}/_rels/{file}.rels")
    };
    let rels = part(&rels_path, "for finding parts")?;
    let mut related = |kind, state| -> Result<Option<String>> {
        let name = rels.as_ref().map(|r| target(r, kind, folder)).transpose()?.flatten();
        name.map_or(Ok(None), |n| part(&n, state))
    };
    let styles = related("/styles", "read")?;
    let theme = related("/theme", "two fonts read")?;
    let core = match &start {
        Some(rels) => target(rels, "/core-properties", "")?
            .map(|n| part(&n, "title read"))
            .transpose()?
            .flatten(),
        None => None,
    };

    let empty = format!("<w:styles xmlns:w=\"{TRANSITIONAL}\"/>");
    let sheet = Document::parse(styles.as_deref().unwrap_or(&empty))?;
    let sheet_ledger = Ledger::of(&sheet)?;
    let doc = Document::parse(&body)?;
    let of_style = |n: &Node| matches!(n.tag_name().name(), "pStyle" | "rStyle" | "tblStyle");
    let named = doc.descendants().filter(of_style).filter_map(|n| Ledger::look(n, "val")).collect();
    let styles = Styles::read(&sheet, &sheet_ledger, theme.as_deref(), &named)?;
    let ledger = Ledger::of(&doc)?;
    let root = doc.root_element();
    if !ours(root) || root.tag_name().name() != "document" {
        return fail(format!("WORD_INPUT: {main} is no Word document"));
    }
    ledger.take(root);
    let converter = Body { styles: &styles, ledger: &ledger, used: RefCell::default() };
    let mut ids = Ids::of(data);
    let mut blocks = String::new();
    let mut map = Vec::new();
    for (n, name) in kid(root, "body").map(|b| converter.inside(b)).unwrap_or_default() {
        if !matches!(name, "p" | "tbl") {
            continue;
        }
        let id = ids.next();
        match name {
            "p" => converter.paragraph(n, None).write(Some(&id), &mut blocks),
            _ => converter.table(n, Some(&id), &mut blocks)?,
        }
        map.push((id, n.id().get_usize()));
        blocks.push('\n');
    }
    let (rules, used) = styles.rules(&converter.used.borrow());
    sheet_ledger.accept(&styles.default_evidence);
    for (i, style) in styles.list.iter().enumerate() {
        if used.contains(&i) {
            sheet_ledger.accept(&style.evidence);
        }
    }
    ledger.close(&doc, "document", &mut report);
    sheet_ledger.close(&sheet, "styles", &mut report);

    let mut title = String::new();
    if let Some(core) = &core {
        let core = Document::parse(core)?;
        let core_ledger = Ledger::of(&core)?;
        core_ledger.take(core.root_element());
        if let Some(node) = core.descendants().find(|n| n.tag_name().name() == "title") {
            let raw = node.text().unwrap_or_default();
            aim::text(&raw.replace(char::is_control, " "), &mut title);
            core_ledger.take(node);
            for parent in node.ancestors().skip(1).filter(Node::is_element) {
                core_ledger.open(parent);
            }
            for c in raw.chars().filter(|c| c.is_control()) {
                core_ledger.replaced_character(node, c);
            }
        }
        core_ledger.close(&core, "core", &mut report);
    }
    let mut out = String::with_capacity(blocks.len() + rules.len() + 1000);
    out.push_str("<!doctype html>\n<html data-aim=\"0.6\">\n<head>\n<meta charset=\"utf-8\">\n");
    let _ = write!(out, "<title>{title}</title>\n<meta name=\"aim-note\"");
    aim::attribute("content", NOTE, &mut out);
    out.push_str(">\n<meta http-equiv=\"Content-Security-Policy\"");
    aim::attribute("content", POLICY, &mut out);
    let _ = write!(
        out,
        ">\n<style id=\"styles\">\n{rules}</style>\n</head>\n<body>\n<main>\n{blocks}</main>\n"
    );
    out.push_str("</body>\n</html>\n");
    let (fresh, _) = crate::export(&out)?;
    crate::oracle::check(&package, &fresh, &report)?;
    out.truncate(out.len() - "</body>\n</html>\n".len());
    let first = format!(
        "<html data-aim=\"0.6\">\n<title>{title}</title>\n<style id=\"styles\">\n{rules}</style>\n<main>\n{blocks}</main>\n"
    );
    // first.html contains hash lines, so the opening html tag has no closing tag there.
    out.push_str(&source::keep(&package, data, &first, &main, &map)?);
    out.push_str("</body>\n</html>\n");
    if out.len() > aim::MOST_SOURCE {
        return fail("AIM_LIMIT: output exceeds the file limit");
    }
    Ok((out, report))
}

pub fn document_part(package: &Package) -> Result<String> {
    let rels = package.text("_rels/.rels")?.unwrap_or_default();
    target(&rels, "/officeDocument", "")?
        .ok_or_else(|| Error("WORD_MAIN: missing relationship".into()))
}

/// The part that a relationship of this kind leads to.
pub(crate) fn target(rels: &str, kind: &str, folder: &str) -> Result<Option<String>> {
    let doc = Document::parse(rels).map_err(Error::from)?;
    let found = doc.root_element().children().find(|n| {
        n.has_tag_name("Relationship")
            && n.attribute("Type").is_some_and(|t| t.ends_with(kind))
            && n.attribute("TargetMode") != Some("External")
    });
    let Some(uri) = found.and_then(|n| n.attribute("Target")) else { return Ok(None) };
    let mut path: Vec<_> = if uri.starts_with('/') {
        Vec::new()
    } else {
        folder.split('/').filter(|x| !x.is_empty()).collect()
    };
    for piece in uri.trim_start_matches('/').split('/') {
        match piece {
            "." => {}
            ".." if path.pop().is_some() => {}
            ".." | "" => return fail("WORD_RELATIONSHIP: invalid part target"),
            _ => path.push(piece),
        }
    }
    Ok(Some(path.join("/")))
}
