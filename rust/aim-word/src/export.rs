//! `.aim` to Word XML: one block, or a whole file in a package of its own.
use crate::{
    Result, aim,
    aim::{Element, Kid, Xml},
    fail,
    ledger::quoted,
    look::{Look, hex, points},
    package::pack,
    table::Borders,
    word::name_for,
};
use std::{
    collections::{BTreeMap, HashMap},
    fmt::Write,
};

const W: &str = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
const RELATIONS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";

/// What a `.aim` text holds that did not get into the Word XML: name, how often.
pub type Left = BTreeMap<String, usize>;

#[derive(Clone, Copy, PartialEq, Default, Debug)]
enum Kind {
    #[default]
    Paragraph,
    Character,
    /// Direct formatting that occurs several times.
    Look,
}

#[derive(Default, Debug)]
struct Class {
    kind: Kind,
    own: Look,
    cell: CellLook,
    full: Look, // of a paragraph style: with its element
    outline: Option<u8>,
    based: Option<String>,
    name: Option<String>,
    place: usize,
}

#[derive(Default, Debug, Clone)]
struct CellLook {
    borders: Borders,
    shade: Option<String>,
    width: Option<String>, // the attributes of w:tcW
}

/// The styles of a `.aim` document, ready to turn its blocks into Word XML.
#[derive(Default, Debug)]
pub struct Sheet {
    elements: BTreeMap<String, Look>, // p, h1 to h6, as far as there are rules
    classes: HashMap<String, Class>,
    tables: BTreeMap<String, (Option<String>, Option<String>, Borders)>, // name, parent
    left: Left,
}

fn count(left: &mut Left, what: String) {
    *left.entry(what).or_default() += 1;
}

impl CellLook {
    fn set(&mut self, name: &str, value: &str) -> bool {
        match name {
            "background" => {
                self.shade =
                    value.strip_prefix('#').filter(|v| hex(v).is_some()).map(str::to_owned);
            }
            "width" => self.width = width(value),
            _ => return self.borders.set(name, value),
        }
        true
    }
}

fn width(value: &str) -> Option<String> {
    if let Some(percent) = value.strip_suffix('%') {
        let fiftieths = (percent.parse::<f64>().ok()? * 50.0).round();
        return Some(format!("w:w=\"{fiftieths}\" w:type=\"pct\""));
    }
    points(value).map(|w| format!("w:w=\"{w}\" w:type=\"dxa\""))
}

impl Sheet {
    /// From the text of `<style id="styles">`.
    pub fn new(styles: &str) -> Result<Self> {
        let mut out = Self::default();
        for (place, (head, body)) in aim::rules(styles)?.into_iter().enumerate() {
            if let Some(name) = head.strip_prefix("@table ") {
                let entry = out.tables.entry(name.to_owned()).or_default();
                for (part, body) in aim::rules(body)? {
                    for (property, value) in aim::declarations(body) {
                        if part == "all" && property == "--name" {
                            entry.0 = Some(aim::unquote(value));
                        } else if part == "all" && property == "--based-on" {
                            entry.1 = Some(value.to_owned());
                        } else if part != "all" || !entry.2.set(property, value) {
                            count(&mut out.left, format!("@table {part}{{{property}}}"));
                        }
                    }
                }
            } else if head == "main" || head.starts_with('@') {
                let kind = head.split(' ').next().unwrap_or_default();
                count(&mut out.left, kind.to_owned());
            } else {
                for selector in head.split(',').map(str::trim) {
                    out.rule(selector, body, place);
                }
            }
        }
        let initial = Look::initial();
        let p = initial.under(out.elements.get("p").unwrap_or(&initial));
        for (tag, look) in &mut out.elements {
            *look = if tag == "p" { p.clone() } else { Look::below_headings(&p).under(look) };
        }
        for class in out.classes.values_mut().filter(|c| c.kind == Kind::Paragraph) {
            let element = out.elements.get(&element(class.outline)).unwrap_or(&initial);
            class.full = element.under(&class.own);
        }
        Ok(out)
    }

    fn rule(&mut self, selector: &str, body: &str, place: usize) {
        let Some(name) = selector.strip_prefix('.') else {
            let look = self.elements.entry(selector.to_owned()).or_default();
            for (property, value) in aim::declarations(body) {
                if !look.set(property, value) {
                    count(&mut self.left, format!("rule {property}"));
                }
            }
            return;
        };
        let class = self.classes.entry(name.to_owned()).or_default();
        class.place = place;
        for (property, value) in aim::declarations(body) {
            match property {
                "--name" => class.name = Some(aim::unquote(value)),
                "--on" => class.kind = Kind::Character,
                "--look" => class.kind = Kind::Look,
                "--based-on" => class.based = Some(value.to_owned()),
                "--outline" => class.outline = value.parse().ok(),
                _ if class.own.set(property, value) || class.cell.set(property, value) => {}
                _ => count(&mut self.left, format!("rule {property}")),
            }
        }
    }

    fn plain(&self, element: &str) -> Look {
        self.elements.get(element).cloned().unwrap_or_else(Look::initial)
    }

    /// The lines of one `.aim` block as Word XML. This is what an editor asks for at every key.
    pub fn block(&self, source: &str) -> Result<(String, Left)> {
        let (mut out, mut left) = (String::with_capacity(source.len() * 3), Left::new());
        let root = aim::parse(source)?;
        for e in root.elements() {
            self.flow(e, &mut out, &mut left);
        }
        Ok((out, left))
    }

    fn flow(&self, e: &Element, out: &mut String, left: &mut Left) {
        match e.tag {
            "p" | "h1" | "h2" | "h3" | "h4" | "h5" | "h6" => self.paragraph(e, out, left),
            "table" => self.table(e, out, left),
            tag => count(left, format!("<{tag}>")),
        }
    }

    // -------------------------------------------------------------- text

    fn paragraph(&self, e: &Element, out: &mut String, left: &mut Left) {
        let (mut style, mut over) = (None, Look::default());
        for class in e.get("class").unwrap_or_default().split(' ').filter(|c| !c.is_empty()) {
            match self.classes.get(class) {
                Some(c) if c.kind == Kind::Look => over = over.under(&c.own),
                Some(c) => style = Some((class, c)),
                None => count(left, format!("class {class}")),
            }
        }
        for (name, value) in e.declarations() {
            if !over.set(name, value) {
                count(left, format!("<{}> {name}", e.tag));
            }
        }
        out.push_str("<w:p>");
        match style {
            Some((id, _)) => drop(write!(out, "<w:pPr><w:pStyle w:val=\"{id}\"/></w:pPr>")),
            None if e.tag != "p" => {
                let _ = write!(out, "<w:pPr><w:pStyle w:val=\"Heading{}\"/></w:pPr>", &e.tag[1..]);
            }
            None => {}
        }
        let look = style.map_or_else(|| self.plain(e.tag), |s| s.1.full.clone());
        self.inline(&e.kids, &look, &over, None, out, left);
        out.push_str("</w:p>");
    }

    /// Words with the look of their paragraph, what stands over it, and the character style.
    fn inline(
        &self,
        kids: &[Kid],
        paragraph: &Look,
        over: &Look,
        style: Option<(&str, &Class)>,
        out: &mut String,
        left: &mut Left,
    ) {
        let mut start = None; // `<w:r>` with its properties, once somebody needs it
        for kid in kids {
            let e = match kid {
                Kid::Element(e) => e,
                Kid::Text(text) => {
                    out.push_str(start.get_or_insert_with(|| run(paragraph, over, style)));
                    words(text, out);
                    out.push_str("</w:r>");
                    continue;
                }
            };
            let (mut over, mut style) = (over.clone(), style);
            match e.tag {
                "br" => {
                    out.push_str(start.get_or_insert_with(|| run(paragraph, &over, style)));
                    out.push_str(match e.get("class") {
                        Some("page") => "<w:br w:type=\"page\"/></w:r>",
                        Some("column") => "<w:br w:type=\"column\"/></w:r>",
                        Some("clear") => "<w:br w:type=\"textWrapping\" w:clear=\"all\"/></w:r>",
                        _ => "<w:br/></w:r>",
                    });
                    continue;
                }
                "b" => over.bold = Some(true),
                "i" => over.italic = Some(true),
                "u" => drop(over.set("text-decoration", "underline")),
                "span" => {}
                tag => count(left, format!("<{tag}>")),
            }
            for (name, value) in &e.attributes {
                match *name {
                    "class" => {
                        for class in value.split(' ') {
                            match self.classes.get(class) {
                                Some(c) => {
                                    over = over.under(&c.own);
                                    if c.kind == Kind::Character {
                                        style = self
                                            .classes
                                            .get_key_value(class)
                                            .map(|(k, c)| (&**k, c));
                                    }
                                }
                                None => count(left, format!("class {class}")),
                            }
                        }
                    }
                    "style" => {
                        for (name, value) in aim::declarations(value) {
                            if !over.set(name, value) {
                                count(left, format!("<{}> {name}", e.tag));
                            }
                        }
                    }
                    name => count(left, format!("<{}> {name}", e.tag)),
                }
            }
            self.inline(&e.kids, paragraph, &over, style, out, left);
        }
    }

    // -------------------------------------------------------------- tables

    fn table(&self, table: &Element, out: &mut String, left: &mut Left) {
        let (mut own, mut fixed) = (CellLook::default(), false);
        for (name, value) in table.declarations() {
            match (name, value) {
                ("table-layout", _) => fixed = value == "fixed",
                ("background", _) => count(left, "<table> background".into()),
                _ if own.set(name, value) => {}
                _ => count(left, format!("<table> {name}")),
            }
        }
        for (name, _) in &table.attributes {
            if !matches!(*name, "id" | "class" | "style") {
                count(left, format!("<table> {name}"));
            }
        }
        out.push_str("<w:tbl><w:tblPr>");
        match table.get("class") {
            Some(class) if self.tables.contains_key(class) => {
                let _ = write!(out, "<w:tblStyle w:val=\"{class}\"/>");
            }
            Some(class) => count(left, format!("class {class}")),
            None => {}
        }
        let auto = "w:w=\"0\" w:type=\"auto\"";
        let _ = write!(out, "<w:tblW {}/>", own.width.as_deref().unwrap_or(auto));
        own.borders.word("tblBorders", false, out);
        if fixed {
            out.push_str("<w:tblLayout w:type=\"fixed\"/>");
        }
        out.push_str("</w:tblPr><w:tblGrid>");
        let (mut widths, mut rows) = (Vec::new(), Vec::new());
        for part in table.elements() {
            match part.tag {
                "colgroup" => {
                    for column in part.elements() {
                        let said =
                            column.declarations().iter().find(|d| d.0 == "width").map(|d| d.1);
                        widths.push(said.and_then(points).unwrap_or(0));
                    }
                }
                "tr" => rows.push(part),
                "thead" => {
                    count(left, "<thead>".into());
                    rows.extend(part.elements());
                }
                tag => count(left, format!("<{tag}>")),
            }
        }
        for w in &widths {
            let _ = write!(out, "<w:gridCol w:w=\"{w}\"/>");
        }
        out.push_str("</w:tblGrid>");
        // merged cells that reach down: first column, columns, rows still to cover, properties
        let mut down: Vec<(usize, usize, usize, String)> = Vec::new();
        for row in rows {
            self.row(row, &widths, &mut down, out, left);
        }
        out.push_str("</w:tbl>");
    }

    fn row(
        &self,
        row: &Element,
        widths: &[i64],
        down: &mut Vec<(usize, usize, usize, String)>,
        out: &mut String,
        left: &mut Left,
    ) {
        let (mut x, mut properties) = (0, String::new());
        for (name, value) in row.declarations() {
            match (name, value.parse::<usize>()) {
                ("--before", Ok(n)) => {
                    x = n;
                    let _ = write!(properties, "<w:gridBefore w:val=\"{n}\"/>");
                }
                ("--after", Ok(n)) => drop(write!(properties, "<w:gridAfter w:val=\"{n}\"/>")),
                _ => count(left, format!("<tr> {name}")),
            }
        }
        out.push_str("<w:tr>");
        if !properties.is_empty() {
            let _ = write!(out, "<w:trPr>{properties}</w:trPr>");
        }
        let mut next = Vec::new();
        let mut cover = |x: &mut usize, out: &mut String, next: &mut Vec<_>| {
            while let Some(i) = down.iter().position(|d| d.0 == *x) {
                let (at, span, rows, properties) = down.swap_remove(i);
                let _ = write!(out, "<w:tc><w:tcPr>{properties}</w:tcPr><w:p/></w:tc>");
                *x += span;
                if rows > 1 {
                    next.push((at, span, rows - 1, properties));
                }
            }
        };
        for cell in row.elements() {
            cover(&mut x, out, &mut next);
            let (span, tall) = (cell.number("colspan"), cell.number("rowspan"));
            let sum = widths.iter().skip(x).take(span).sum::<i64>();
            let (mut own, mut over) = (CellLook::default(), Look::default());
            for class in cell.get("class").unwrap_or_default().split(' ').filter(|c| !c.is_empty())
            {
                match self.classes.get(class).filter(|c| c.kind == Kind::Look) {
                    Some(c) => {
                        over = over.under(&c.own);
                        own.borders = own.borders.under(&c.cell.borders);
                        own.shade = c.cell.shade.clone().or(own.shade);
                    }
                    None => count(left, format!("class {class}")),
                }
            }
            for (name, value) in cell.declarations() {
                if !own.set(name, value) && !over.set(name, value) {
                    count(left, format!("<td> {name}"));
                }
            }
            let width = own.width.take().unwrap_or_else(|| match sum {
                0 => "w:w=\"0\" w:type=\"auto\"".into(),
                w => format!("w:w=\"{w}\" w:type=\"dxa\""),
            });
            let properties = |merge: &str| {
                let mut p = format!("<w:tcW {width}/>");
                if span > 1 {
                    let _ = write!(p, "<w:gridSpan w:val=\"{span}\"/>");
                }
                p.push_str(merge);
                own.borders.word("tcBorders", true, &mut p);
                if let Some(fill) = &own.shade {
                    let _ =
                        write!(p, "<w:shd w:val=\"clear\" w:color=\"auto\" w:fill=\"{fill}\"/>");
                }
                p
            };
            let merge = if tall > 1 { "<w:vMerge w:val=\"restart\"/>" } else { "" };
            let _ = write!(out, "<w:tc><w:tcPr>{}</w:tcPr>", properties(merge));
            if tall > 1 {
                next.push((x, span, tall - 1, properties("<w:vMerge/>")));
            }
            self.content(cell, &over, out, left);
            out.push_str("</w:tc>");
            x += span;
        }
        cover(&mut x, out, &mut next);
        *down = next;
        out.push_str("</w:tr>");
    }

    /// What a cell holds: blocks, or the text of one plain paragraph.
    fn content(&self, cell: &Element, over: &Look, out: &mut String, left: &mut Left) {
        let block =
            |e: &&Element| matches!(e.tag.as_bytes(), b"p" | b"table" | [b'h', b'1'..=b'6']);
        if cell.elements().any(|e| block(&e)) {
            cell.elements().for_each(|e| self.flow(e, out, left));
            if cell.elements().last().is_some_and(|e| e.tag == "table") {
                out.push_str("<w:p/>"); // Word wants a paragraph at the end of a cell
            }
        } else {
            out.push_str("<w:p>");
            self.inline(&cell.kids, &self.plain("p"), over, None, out, left);
            out.push_str("</w:p>");
        }
    }

    // -------------------------------------------------------------- styles.xml

    fn styles(&self) -> String {
        let normal = self.plain("p");
        let nothing = Look::default();
        let defaults = Look { font: normal.font.clone(), size: normal.size, ..Look::default() };
        let mut out = format!("{HEAD}<w:styles xmlns:w=\"{W}\"><w:docDefaults><w:rPrDefault>");
        defaults.word(None, &mut out);
        out.push_str("</w:rPrDefault><w:pPrDefault/></w:docDefaults>");
        out.push_str("<w:style w:type=\"paragraph\" w:default=\"1\" w:styleId=\"Normal\"><w:name w:val=\"Normal\"/>");
        let rest = normal.without(&Look::initial());
        Look { font: None, size: None, ..rest }.word(None, &mut out);
        out.push_str("</w:style><w:style w:type=\"character\" w:default=\"1\" w:styleId=\"DefaultParagraphFont\"><w:name w:val=\"Default Paragraph Font\"/></w:style>");
        out.push_str("<w:style w:type=\"table\" w:default=\"1\" w:styleId=\"TableNormal\"><w:name w:val=\"Normal Table\"/><w:tblPr><w:tblInd w:w=\"0\" w:type=\"dxa\"/><w:tblCellMar><w:top w:w=\"0\" w:type=\"dxa\"/><w:left w:w=\"108\" w:type=\"dxa\"/><w:bottom w:w=\"0\" w:type=\"dxa\"/><w:right w:w=\"108\" w:type=\"dxa\"/></w:tblCellMar></w:tblPr></w:style>");
        for (tag, look) in self.elements.iter().filter(|e| e.0 != "p") {
            let level = &tag[1..];
            style(
                &mut out,
                "paragraph",
                &format!("Heading{level}"),
                &format!("heading {level}"),
                Some("Normal"),
            );
            let _ = write!(
                out,
                "<w:pPr><w:outlineLvl w:val=\"{}\"/></w:pPr>",
                level.parse().unwrap_or(1) - 1
            );
            look.without(&normal).word(None, &mut out);
            out.push_str("</w:style>");
        }
        let mut classes: Vec<_> = self.classes.iter().filter(|c| c.1.kind != Kind::Look).collect();
        classes.sort_by_key(|c| (c.1.place, c.0));
        for (id, class) in classes {
            let name = class.name.clone().unwrap_or_else(|| name_for(id));
            let own = element(class.outline);
            let parent = match (class.based.as_deref(), class.kind) {
                (Some("none"), _) => None,
                (None, Kind::Character) => Some("DefaultParagraphFont"),
                (named, _) => Some(named.unwrap_or(&own)),
            };
            let (kind, base, look) = if class.kind == Kind::Character {
                let base = parent.and_then(|p| self.classes.get(p)).map_or(&nothing, |c| &c.own);
                let mut look = class.own.without(base);
                look.bold = look
                    .bold
                    .or((base.bold == Some(true) && class.own.bold.is_none()).then_some(false));
                look.italic = look
                    .italic
                    .or((base.italic == Some(true) && class.own.italic.is_none()).then_some(false));
                ("character", None, look)
            } else {
                let base = match parent {
                    None => Look::initial().under(&defaults),
                    Some(p) => {
                        self.classes.get(p).map_or_else(|| self.plain(p), |c| c.full.clone())
                    }
                };
                ("paragraph", Some(()), class.full.without(&base))
            };
            let parent = parent.map(|p| match p.strip_prefix('h') {
                Some(level) if self.elements.contains_key(p) => format!("Heading{level}"),
                _ if p == "p" => "Normal".to_owned(),
                _ => p.to_owned(),
            });
            style(&mut out, kind, id, &name, parent.as_deref());
            if let (Some(()), Some(l)) = (base, class.outline) {
                let _ =
                    write!(out, "<w:pPr><w:outlineLvl w:val=\"{}\"/></w:pPr>", l.saturating_sub(1));
            }
            look.word(None, &mut out);
            out.push_str("</w:style>");
        }
        for (id, (name, parent, borders)) in &self.tables {
            let name = name.clone().unwrap_or_else(|| name_for(id));
            let parent = parent.as_deref().unwrap_or("TableNormal");
            style(&mut out, "table", id, &name, Some(parent).filter(|p| *p != "none"));
            out.push_str("<w:tblPr>");
            borders.word("tblBorders", false, &mut out);
            out.push_str("</w:tblPr></w:style>");
        }
        out + "</w:styles>"
    }
}

fn style(out: &mut String, kind: &str, id: &str, name: &str, based: Option<&str>) {
    let _ = write!(
        out,
        "<w:style w:type=\"{kind}\" w:styleId=\"{id}\"><w:name w:val=\"{}\"/>",
        Xml(name)
    );
    if let Some(based) = based {
        let _ = write!(out, "<w:basedOn w:val=\"{based}\"/>");
    }
}

/// The element that a style of this outline level stands on.
fn element(outline: Option<u8>) -> String {
    match outline {
        Some(l @ 1..=6) => format!("h{l}"),
        _ => "p".to_owned(),
    }
}

/// The start of a run whose words look so.
fn run(paragraph: &Look, over: &Look, style: Option<(&str, &Class)>) -> String {
    let nothing = Look::default();
    let base = paragraph.styled(style.map_or(&nothing, |s| &s.1.own), &nothing);
    let mut out = String::from("<w:r>");
    paragraph.under(over).without(&base).word(style.map(|s| s.0), &mut out);
    out
}

/// Text in `w:t`, with the characters that are elements in Word.
fn words(text: &str, out: &mut String) {
    let mut rest = text;
    while !rest.is_empty() {
        let end = rest.find(['\t', '\u{ad}', '\u{2011}']).unwrap_or(rest.len());
        let (now, later) = rest.split_at(end);
        if !now.is_empty() {
            let space = |c: char| c.is_ascii_whitespace();
            let keep = now.starts_with(space) || now.ends_with(space);
            out.push_str(if keep { "<w:t xml:space=\"preserve\">" } else { "<w:t>" });
            let _ = write!(out, "{}</w:t>", Xml(now));
        }
        let mut letters = later.chars();
        out.push_str(match letters.next() {
            Some('\t') => "<w:tab/>",
            Some('\u{ad}') => "<w:softHyphen/>",
            Some(_) => "<w:noBreakHyphen/>",
            None => "",
        });
        rest = letters.as_str();
    }
}

// ------------------------------------------------------------------ the file

const HEAD: &str = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n";

/// A `.aim` document as a Word file, and as JSON what did not get into it.
pub fn export(source: &str) -> Result<(Vec<u8>, String)> {
    let file = aim::parse(source)?;
    let Some(html) = file.elements().find(|e| e.tag == "html") else { return fail("no <html>") };
    let part = |name: &str| html.elements().find(|e| e.tag == name);
    let (Some(head), Some(body)) = (part("head"), part("body")) else {
        return fail("no <head> or no <body>");
    };
    let text = |e: Option<&Element>| match e.and_then(|e| e.kids.first()) {
        Some(Kid::Text(text)) => text.to_string(),
        _ => String::new(),
    };
    let styles = head.elements().find(|e| e.tag == "style" && e.get("id") == Some("styles"));
    let sheet = Sheet::new(&text(styles))?;
    let mut left = sheet.left.clone();
    let mut xml = format!("{HEAD}<w:document xmlns:w=\"{W}\"><w:body>");
    for part in body.elements() {
        if part.tag == "main" {
            part.elements().for_each(|e| sheet.flow(e, &mut xml, &mut left));
        } else if part.get("id") != Some("aim-engine") {
            count(&mut left, format!("<{}>", part.tag));
        }
    }
    xml.push_str("<w:sectPr><w:pgSz w:w=\"11906\" w:h=\"16838\"/><w:pgMar w:top=\"1440\" w:right=\"1440\" w:bottom=\"1440\" w:left=\"1440\" w:header=\"720\" w:footer=\"720\" w:gutter=\"0\"/></w:sectPr></w:body></w:document>");

    let title = text(head.elements().find(|e| e.tag == "title"));
    let core = format!(
        "{HEAD}<cp:coreProperties xmlns:cp=\"http://schemas.openxmlformats.org/package/2006/metadata/core-properties\" xmlns:dc=\"http://purl.org/dc/elements/1.1/\"><dc:title>{}</dc:title></cp:coreProperties>",
        Xml(&title)
    );
    let relations = |rows: &[(&str, &str)]| {
        let mut out = format!(
            "{HEAD}<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">"
        );
        for (i, (kind, target)) in rows.iter().enumerate() {
            let _ = write!(
                out,
                "<Relationship Id=\"rId{}\" Type=\"{kind}\" Target=\"{target}\"/>",
                i + 1
            );
        }
        out + "</Relationships>"
    };
    let word = "application/vnd.openxmlformats-officedocument.wordprocessingml";
    let types = format!(
        "{HEAD}<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\"><Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/><Default Extension=\"xml\" ContentType=\"application/xml\"/><Override PartName=\"/word/document.xml\" ContentType=\"{word}.document.main+xml\"/><Override PartName=\"/word/styles.xml\" ContentType=\"{word}.styles+xml\"/><Override PartName=\"/docProps/core.xml\" ContentType=\"application/vnd.openxmlformats-package.core-properties+xml\"/></Types>"
    );
    let start = relations(&[
        (&format!("{RELATIONS}/officeDocument"), "word/document.xml"),
        (
            "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties",
            "docProps/core.xml",
        ),
    ]);
    let bytes = pack(&[
        ("[Content_Types].xml", &types),
        ("_rels/.rels", &start),
        ("docProps/core.xml", &core),
        (
            "word/_rels/document.xml.rels",
            &relations(&[(&format!("{RELATIONS}/styles"), "styles.xml")]),
        ),
        ("word/document.xml", &xml),
        ("word/styles.xml", &sheet.styles()),
    ]);
    Ok((bytes, listed(&left)))
}

pub fn listed(left: &Left) -> String {
    let rows: Vec<_> = left.iter().map(|(name, n)| format!("{}:{n}", quoted(name))).collect();
    format!("{{\"listed\":{{{}}}}}", rows.join(","))
}
