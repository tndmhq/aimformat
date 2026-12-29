//! Independently evaluates the rendered properties used by the converter.
//! It reads both Word packages, including the generated package before any kept
//! part is copied back. No import style, table, or text representation is used.
use crate::{Result, fail, ledger::Report, package::Package};
use roxmltree::{Document, Node};
use std::collections::{BTreeMap, HashMap, HashSet};

const W: &str = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
const STRICT: &str = "http://purl.oclc.org/ooxml/wordprocessingml/main";
const XML: &str = "http://www.w3.org/XML/1998/namespace";
const TOGGLES: &[&str] = &[
    "b",
    "i",
    "bCs",
    "iCs",
    "caps",
    "smallCaps",
    "strike",
    "dstrike",
    "outline",
    "shadow",
    "emboss",
    "imprint",
    "vanish",
    "specVanish",
];
type Properties = BTreeMap<String, String>;
type Events = Vec<(String, Properties)>;

fn word(n: Node) -> bool {
    matches!(n.tag_name().namespace(), Some(W | STRICT))
}

fn child<'a, 'i>(n: Node<'a, 'i>, tag: &str) -> Option<Node<'a, 'i>> {
    n.children().find(|c| word(*c) && c.has_tag_name(tag))
}

fn attr<'a>(n: Node<'a, '_>, name: &str) -> Option<&'a str> {
    n.attribute((n.tag_name().namespace()?, name))
}

fn value<'a>(n: Option<Node<'a, '_>>) -> Option<&'a str> {
    attr(n?, "val")
}

fn contents<'a, 'i>(n: Node<'a, 'i>) -> impl Iterator<Item = Node<'a, 'i>> {
    // Walk through content wrappers, stopping at the next real child.
    let mut pending: Vec<_> = n.children().rev().filter(|c| word(*c)).collect();
    std::iter::from_fn(move || {
        while let Some(n) = pending.pop() {
            match n.tag_name().name() {
                "sdt" | "sdtContent" | "customXml" | "smartTag" | "hyperlink" | "fldSimple"
                | "del" | "moveFrom" | "bdo" => {
                    pending.extend(n.children().rev().filter(|c| word(*c)))
                }
                _ => return Some(n),
            }
        }
        None
    })
}

fn part(package: &Package, rels: &str, suffix: &str, parent: &str) -> Result<Option<String>> {
    let Some(xml) = package.text(rels)? else { return Ok(None) };
    let tree = Document::parse(&xml)?;
    Ok(tree.root_element().children().find_map(|n| {
        let kind = n.attribute("Type")?;
        if !kind.ends_with(suffix) || n.attribute("TargetMode") == Some("External") {
            return None;
        }
        let target = n.attribute("Target")?;
        if target.starts_with('/') {
            return Some(target.trim_start_matches('/').to_owned());
        }
        let mut path: Vec<_> = parent.split('/').filter(|s| !s.is_empty()).collect();
        for entry in target.split('/') {
            match entry {
                "." => {}
                ".." => {
                    path.pop()?;
                }
                _ => path.push(entry),
            }
        }
        Some(path.join("/"))
    }))
}

struct Styles<'a, 'i> {
    by_id: HashMap<&'a str, Node<'a, 'i>>,
    normal: Option<Node<'a, 'i>>,
    default_table: Option<Node<'a, 'i>>,
    default_character: Option<Node<'a, 'i>>,
    defaults: Properties,
    fonts: [Option<String>; 2],
    report: Option<&'a Report>,
}

impl<'a, 'i: 'a> Styles<'a, 'i> {
    fn read(
        style: Option<&'a Document<'i>>,
        theme: Option<&Document>,
        report: Option<&'a Report>,
    ) -> Self {
        let fonts = ["minorFont", "majorFont"].map(|name| {
            theme?
                .descendants()
                .find(|n| n.has_tag_name(name))?
                .children()
                .find(|n| n.has_tag_name("latin"))?
                .attribute("typeface")
                .filter(|s| !s.is_empty())
                .map(str::to_owned)
        });
        let mut result = Self {
            by_id: HashMap::new(),
            normal: None,
            default_table: None,
            default_character: None,
            defaults: Properties::new(),
            fonts,
            report,
        };
        let Some(root) = style.map(Document::root_element) else { return result };
        for n in root.children().filter(|&n| word(n) && n.has_tag_name("style")) {
            let Some(id) = attr(n, "styleId") else { continue };
            result.by_id.entry(id).or_insert(n);
            if matches!(attr(n, "default"), Some("1" | "true" | "on")) {
                match attr(n, "type").unwrap_or("paragraph") {
                    "paragraph" => result.normal = Some(n),
                    "table" => result.default_table = Some(n),
                    "character" => result.default_character = Some(n),
                    _ => {}
                }
            }
        }
        if let Some(r) = child(root, "docDefaults")
            .and_then(|d| child(d, "rPrDefault"))
            .and_then(|d| child(d, "rPr"))
        {
            result.defaults = result.read_run(r, "styles");
        }
        result
    }

    fn chain(&self, id: Option<&str>, kind: &str) -> Vec<Node<'a, 'i>> {
        let mut seen = HashSet::new();
        let mut chain = Vec::new();
        let mut current = id;
        while let Some(n) = current.and_then(|s| self.by_id.get(s).copied()) {
            if attr(n, "type").unwrap_or("paragraph") != kind || !seen.insert(n.id()) {
                break;
            }
            chain.push(n);
            current = value(child(n, "basedOn"));
        }
        chain.reverse();
        chain
    }

    fn default_chain(&self, default: Option<Node<'a, 'i>>, kind: &str) -> Vec<Node<'a, 'i>> {
        let Some(n) = default else { return Vec::new() };
        let mut chain = self.chain(value(child(n, "basedOn")), kind);
        if !chain.contains(&n) {
            chain.push(n);
        }
        chain
    }

    fn read_run(&self, p: Node, part: &str) -> Properties {
        let mut result = Properties::new();
        for n in p.children().filter(|&n| word(n)) {
            if self.report.is_some_and(|r| r.omitted(part, n.range().start)) {
                continue;
            }
            let key = n.tag_name().name();
            let val = attr(n, "val");
            let v = if TOGGLES.contains(&key) {
                match val {
                    None | Some("1" | "true" | "on") => Some("true".to_owned()),
                    Some("0" | "false" | "off") => Some("false".to_owned()),
                    _ => None,
                }
            } else {
                match key {
                    "sz" => val.and_then(|v| v.parse::<u16>().ok()).map(|v| v.to_string()),
                    "color" => val.map(str::to_ascii_lowercase),
                    "u" => val.map(|v| {
                        if v == "none" {
                            v.to_owned()
                        } else {
                            format!(
                                "{v} {}",
                                attr(n, "color").unwrap_or("auto").to_ascii_lowercase()
                            )
                        }
                    }),
                    "rFonts" => attr(n, "asciiTheme")
                        .and_then(|t| match t {
                            "majorAscii" | "majorHAnsi" => self.fonts[1].clone(),
                            "minorAscii" | "minorHAnsi" => self.fonts[0].clone(),
                            _ => None,
                        })
                        .or_else(|| attr(n, "ascii").map(str::to_owned)),
                    _ => None,
                }
            };
            if let Some(v) = v {
                result.insert(key.to_owned(), v);
            }
        }
        result
    }

    fn layer(&self, holder: Node, into: &mut Properties) {
        if let Some(r) = child(holder, "rPr") {
            for (name, val) in self.read_run(r, "styles") {
                if !TOGGLES.contains(&&*name) {
                    into.insert(name, val);
                } else if val == "true" {
                    let was = into.get(&name).is_some_and(|s| s == "true");
                    into.insert(name, (!was).to_string());
                }
            }
        }
    }

    fn paragraph(&self, p: Node, inherited: &Properties, at: &str, out: &mut Events) {
        let mut props = inherited.clone();
        let id = child(p, "pPr").and_then(|n| value(child(n, "pStyle")));
        let mut chain = self.chain(id, "paragraph");
        if chain.is_empty() {
            chain = self.default_chain(self.normal, "paragraph");
        }
        for n in chain {
            self.layer(n, &mut props);
        }
        let mut mark = props.clone();
        if let Some(r) = child(p, "pPr").and_then(|n| child(n, "rPr")) {
            mark.extend(self.read_run(r, "document"));
        }
        out.push((format!("{at} mark"), mark));
        let mut groups: Vec<(Properties, String)> = Vec::new();
        for run in contents(p).filter(|n| n.has_tag_name("r")) {
            let mut look = props.clone();
            let r = child(run, "rPr");
            let named = r.and_then(|n| value(child(n, "rStyle")));
            let mut chain = self.chain(named, "character");
            if chain.is_empty() {
                chain = self.default_chain(self.default_character, "character");
            }
            for n in chain {
                self.layer(n, &mut look);
            }
            if let Some(r) = r {
                look.extend(self.read_run(r, "document"));
            }
            for n in contents(run) {
                let spelling: String = match n.tag_name().name() {
                    "t" | "delText" => {
                        let raw: String =
                            n.children().filter(|c| c.is_text()).filter_map(|c| c.text()).collect();
                        let raw = if n.attribute((XML, "space")) == Some("preserve") {
                            &raw
                        } else {
                            raw.trim_matches([' ', '\r', '\n', '\t'])
                        };
                        raw.chars()
                            .filter_map(|c| {
                                if self.report.is_some_and(|r| r.substituted(n.range().start, c)) {
                                    return matches!(c, '\r' | '\n').then_some(' ');
                                }
                                Some(c)
                            })
                            .collect()
                    }
                    "tab" => "\t".into(),
                    "softHyphen" => "\u{ad}".into(),
                    "noBreakHyphen" => "\u{2011}".into(),
                    "cr" => "\n".into(),
                    "br" => match attr(n, "type") {
                        Some("page") => "\x0c".into(),
                        Some("column") => "\x0b".into(),
                        _ if attr(n, "clear") == Some("all") => "\u{e000}".into(),
                        _ => "\n".into(),
                    },
                    _ => continue,
                };
                if spelling.is_empty() {
                    continue;
                }
                match groups.last_mut() {
                    Some((have, text)) if *have == look => text.push_str(&spelling),
                    _ => groups.push((look.clone(), spelling)),
                }
            }
        }
        let mut offset = 1;
        for (mut look, text) in groups {
            let len = text.chars().count();
            look.insert("text".into(), text);
            out.push((format!("{at} letter {offset}"), look));
            offset += len;
        }
    }

    fn flow(&self, body: Node, inherited: &Properties, at: &str, out: &mut Events) {
        for (i, n) in
            contents(body).filter(|n| matches!(n.tag_name().name(), "p" | "tbl")).enumerate()
        {
            let at = format!("{at}/{}", i + 1);
            if n.has_tag_name("p") {
                self.paragraph(n, inherited, &at, out);
            } else {
                self.table(n, inherited, &at, out);
            }
        }
    }

    fn projected<'n, 's>(&self, node: Option<Node<'n, 's>>) -> Option<Node<'n, 's>> {
        node.filter(|n| !self.report.is_some_and(|r| r.omitted("document", n.range().start)))
    }

    fn table(&self, table: Node, inherited: &Properties, at: &str, out: &mut Events) {
        let p = child(table, "tblPr");
        let id = p.and_then(|p| value(child(p, "tblStyle")));
        let mut chain = self.chain(id, "table");
        if chain.is_empty() {
            chain = self.default_chain(self.default_table, "table");
        }
        let mut run = inherited.clone();
        let mut style = Properties::new();
        for &s in &chain {
            self.layer(s, &mut run);
            if let Some(p) = child(s, "tblPr") {
                borders(child(p, "tblBorders"), &mut style, self.report, "styles");
            }
        }
        if let Some(p) = p {
            borders(child(p, "tblBorders"), &mut style, self.report, "document");
            if let Some(w) = width(self.projected(child(p, "tblW")), 0) {
                style.insert("tblW".into(), w);
            }
            if attr_opt(child(p, "tblLayout"), "type") == Some("fixed") {
                style.insert("tblLayout".into(), "fixed".into());
            }
        }
        let grid: Vec<_> = child(table, "tblGrid")
            .into_iter()
            .flat_map(|n| n.children())
            .filter(|n| word(*n) && n.has_tag_name("gridCol"))
            .map(|n| numeric(attr(n, "w")).unwrap_or(0))
            .collect();
        style.insert("tblGrid".into(), format!("{grid:?}"));
        out.push((format!("{at} table"), style));
        let rows: Vec<_> = contents(table).filter(|n| n.has_tag_name("tr")).collect();
        let look = p.and_then(|p| child(p, "tblLook"));
        let bits = value(look).and_then(|v| u16::from_str_radix(v, 16).ok()).unwrap_or(0);
        let flag = |name, bit| match attr_opt(look, name) {
            Some("1" | "true" | "on") => true,
            Some("0" | "false" | "off") => false,
            _ => bits & bit != 0,
        };
        let first_row = flag("firstRow", 0x20);
        let last_row = flag("lastRow", 0x40);
        let first_col = flag("firstColumn", 0x80);
        let last_col = flag("lastColumn", 0x100);
        let band = |name| {
            chain
                .iter()
                .rev()
                .find_map(|&s| {
                    child(s, "tblPr")
                        .and_then(|p| value(child(p, name)))
                        .and_then(|v| v.parse::<usize>().ok())
                })
                .unwrap_or(1)
                .max(1)
        };
        let band_rows = band("tblStyleRowBandSize");
        let band_cols = band("tblStyleColBandSize");
        for (y, &row) in rows.iter().enumerate() {
            let at = format!("{at} row {}", y + 1);
            let rp = child(row, "trPr");
            let before = rp.and_then(|p| value(child(p, "gridBefore"))).unwrap_or("0");
            let after = rp.and_then(|p| value(child(p, "gridAfter"))).unwrap_or("0");
            let mut column = before.parse::<usize>().unwrap_or(0);
            out.push((
                at.clone(),
                Properties::from([
                    ("gridBefore".into(), before.into()),
                    ("gridAfter".into(), after.into()),
                ]),
            ));
            for cell in contents(row).filter(|n| n.has_tag_name("tc")) {
                let at = format!("{at} cell {}", column.saturating_add(1));
                let cp = child(cell, "tcPr");
                let span = cp
                    .and_then(|p| value(child(p, "gridSpan")))
                    .and_then(|v| v.parse::<usize>().ok())
                    .unwrap_or(1)
                    .max(1);
                let merge = cp
                    .and_then(|p| child(p, "vMerge"))
                    .map(|m| if attr(m, "val") == Some("restart") { "restart" } else { "continue" })
                    .unwrap_or("none");
                let mut state = Properties::from([
                    ("gridSpan".into(), span.to_string()),
                    ("vMerge".into(), merge.into()),
                ]);
                if merge != "continue"
                    && let Some(p) = cp
                {
                    borders(child(p, "tcBorders"), &mut state, self.report, "document");
                    if let Some(fill) =
                        attr_opt(self.projected(child(p, "shd")), "fill").filter(|c| *c != "auto")
                    {
                        state.insert("shd".into(), fill.to_ascii_lowercase());
                    }
                    let grid_width = grid
                        .iter()
                        .skip(column)
                        .take(span)
                        .copied()
                        .fold(0i64, i64::saturating_add);
                    if let Some(w) = width(self.projected(child(p, "tcW")), grid_width) {
                        state.insert("tcW".into(), w);
                    }
                }
                out.push((at.clone(), state));
                if merge != "continue" {
                    let top = first_row && y == 0;
                    let bottom = last_row && y + 1 == rows.len() && y != 0;
                    let left = first_col && column == 0;
                    let right = last_col && column + span == grid.len();
                    let row_band = y.saturating_sub(usize::from(first_row)) / band_rows % 2;
                    let col_band = column.saturating_sub(usize::from(first_col)) / band_cols % 2;
                    let conditions = [
                        ("wholeTable", true),
                        ("band1Horz", !flag("noHBand", 0x200) && !top && !bottom && row_band == 0),
                        ("band2Horz", !flag("noHBand", 0x200) && !top && !bottom && row_band == 1),
                        ("band1Vert", !flag("noVBand", 0x400) && !left && !right && col_band == 0),
                        ("band2Vert", !flag("noVBand", 0x400) && !left && !right && col_band == 1),
                        ("firstCol", left),
                        ("lastCol", right),
                        ("firstRow", top),
                        ("lastRow", bottom),
                        ("nwCell", top && left),
                        ("neCell", top && right),
                        ("swCell", bottom && left),
                        ("seCell", bottom && right),
                    ];
                    let mut cell_run = run.clone();
                    for (kind, active) in conditions {
                        if active {
                            for &s in &chain {
                                for part in s.children().filter(|n| {
                                    word(*n)
                                        && n.has_tag_name("tblStylePr")
                                        && attr(*n, "type") == Some(kind)
                                }) {
                                    self.layer(part, &mut cell_run);
                                }
                            }
                        }
                    }
                    self.flow(cell, &cell_run, &at, out);
                }
                column = column.saturating_add(span);
            }
        }
    }
}

fn attr_opt<'a>(n: Option<Node<'a, '_>>, name: &str) -> Option<&'a str> {
    attr(n?, name)
}

fn numeric(raw: Option<&str>) -> Option<i64> {
    raw?.parse::<f64>().ok().filter(|f| f.is_finite()).map(|v| v.round() as i64)
}

fn width(node: Option<Node>, grid: i64) -> Option<String> {
    let node = node?;
    let value = attr(node, "w")?;
    if let Some(percent) = value.strip_suffix('%') {
        let n = (percent.parse::<f64>().ok()? * 50.0).round() as i64;
        return Some(format!("pct {n}"));
    }
    let n = numeric(Some(value))?;
    match attr(node, "type").unwrap_or("dxa") {
        "pct" if n != 0 => Some(format!("pct {n}")),
        "dxa" if n != 0 && n != grid => Some(format!("dxa {n}")),
        _ => None,
    }
}

fn borders(holder: Option<Node>, into: &mut Properties, report: Option<&Report>, part: &str) {
    for n in holder.into_iter().flat_map(|n| n.children()).filter(|n| word(*n)) {
        if report.is_some_and(|r| r.omitted(part, n.range().start)) {
            continue;
        }
        let name = match n.tag_name().name() {
            "start" => "left",
            "end" => "right",
            name => name,
        };
        let val = attr(n, "val").unwrap_or("nil");
        let property = format!("border {name}");
        if matches!(val, "nil" | "none") {
            into.remove(&property);
        } else {
            let sz = attr(n, "sz").unwrap_or("4");
            let colour = attr(n, "color").unwrap_or("auto").to_ascii_lowercase();
            into.insert(property, format!("{val} {sz} {colour}"));
        }
    }
}

fn snapshot(package: &Package, report: Option<&Report>) -> Result<Events> {
    let main = part(package, "_rels/.rels", "/officeDocument", "")?
        .ok_or_else(|| crate::Error("PARITY_READ: missing main relationship".into()))?;
    let body = package
        .text(&main)?
        .ok_or_else(|| crate::Error("PARITY_READ: missing main part".into()))?;
    let (folder, leaf) = main.rsplit_once('/').unwrap_or(("", &main));
    let rels = if folder.is_empty() {
        format!("_rels/{leaf}.rels")
    } else {
        format!("{folder}/_rels/{leaf}.rels")
    };
    let read = |kind| -> Result<Option<String>> {
        match part(package, &rels, kind, folder)? {
            Some(path) => package.text(&path),
            None => Ok(None),
        }
    };
    let (styles, theme) = (read("/styles")?, read("/theme")?);
    let tree = Document::parse(&body)?;
    let Some(body) = child(tree.root_element(), "body") else {
        return fail("PARITY_READ: missing Word body");
    };
    evaluate(body, styles.as_deref(), theme.as_deref(), report)
}

fn evaluate(
    body: Node,
    styles: Option<&str>,
    theme: Option<&str>,
    report: Option<&Report>,
) -> Result<Events> {
    let styles = styles.map(Document::parse).transpose()?;
    let theme = theme.map(Document::parse).transpose()?;
    let style = Styles::read(styles.as_ref(), theme.as_ref(), report);
    let mut base: Properties =
        [("sz", "20"), ("rFonts", "Times New Roman"), ("color", "auto"), ("u", "none")]
            .into_iter()
            .chain(TOGGLES.iter().map(|&t| (t, "false")))
            .map(|(k, v)| (k.into(), v.into()))
            .collect();
    base.extend(style.defaults.clone());
    let mut out = Vec::new();
    style.flow(body, &base, "main", &mut out);
    Ok(out)
}

pub fn check(original: &Package, generated: &[u8], report: &Report) -> Result<()> {
    let expected = snapshot(original, Some(report))?;
    let actual = snapshot(&Package::open(generated)?, None)?;
    compare(&expected, &actual)
}

pub fn check_block(
    original: Node,
    styles: Option<&str>,
    theme: Option<&str>,
    generated: &str,
    generated_styles: &str,
    report: &Report,
) -> Result<()> {
    let expected = evaluate(original, styles, theme, Some(report))?;
    let xml = format!("<w:body xmlns:w=\"{W}\">{generated}</w:body>");
    let tree = Document::parse(&xml)?;
    let actual = evaluate(tree.root_element(), Some(generated_styles), None, None)?;
    compare(&expected, &actual)
}

fn compare(expected: &Events, actual: &Events) -> Result<()> {
    for ((at, before), (there, after)) in expected.iter().zip(actual) {
        if at != there {
            return fail(format!("PARITY_STRUCTURE: {at} became {there}"));
        }
        for key in before.keys().chain(after.keys()) {
            let (one, two) = (before.get(key), after.get(key));
            if one != two {
                return fail(format!("PARITY_FORMAT: {at} {key} {one:?} became {two:?}"));
            }
        }
    }
    if expected.len() != actual.len() {
        let at = expected.get(actual.len()).or_else(|| actual.get(expected.len())).map(|e| &e.0);
        return fail(format!("PARITY_STRUCTURE: different element count near {at:?}"));
    }
    Ok(())
}
