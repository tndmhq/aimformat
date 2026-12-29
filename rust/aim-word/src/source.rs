//! Original package parts and byte-range patches for supported imported-block edits.
use crate::xml::{Buffer, Output};
use crate::{
    Result,
    aim::{self, Element, Kid, Xml},
    fail,
    ledger::quoted,
    package::{MOST_PACKED, Package, Writer, sha256},
    word::{document_part, original_blocks, projected_text, table_paragraphs, word_text_nodes},
};
use roxmltree::{Document, Node};
use std::{fmt::Write, ops::Range};

const FIRST: &str = "aim/first.html";
const MANIFEST: &str = "aim/manifest.json";
pub const KIND: &str = "application/aim-source";

fn hash(bytes: &[u8]) -> String {
    let mut value = String::from("sha256:");
    for b in sha256(bytes) {
        let _ = write!(value, "{b:02x}");
    }
    value
}

pub fn keep(
    package: &Package,
    data: &[u8],
    first: &str,
    part: &str,
    map: &[(String, usize)],
) -> Result<String> {
    let mut archive = Writer::default();
    for original in package.parts() {
        archive.copy(package, original)?;
    }
    let manifest = manifest(&hash(data), part, map);
    archive.add(FIRST, first.as_bytes())?;
    archive.add(MANIFEST, manifest.as_bytes())?;
    let bytes = archive.finish();
    let digest = hash(&bytes);
    Ok(format!("<script type=\"{KIND}\" data-hash=\"{digest}\">{}</script>\n", encode(&bytes)))
}

fn manifest(digest: &str, part: &str, map: &[(String, usize)]) -> String {
    let mut out = format!(
        r#"{{"canonical":"0.6","converter":"aim-word","name":null,"sha256":{},"map":{{"#,
        quoted(digest)
    );
    let part = quoted(part);
    for (i, (id, number)) in map.iter().enumerate() {
        let _ = write!(
            out,
            r#"{}{}:{{"part":{part},"element":{number}}}"#,
            if i == 0 { "" } else { "," },
            quoted(id)
        );
    }
    out + r#"},"pictures":{},"kept":{}}"#
}

pub fn restore(
    source: &Element,
    html: &Element,
    head: &Element,
    body: &Element,
) -> Result<Vec<u8>> {
    let [Kid::Text(raw)] = &*source.kids else { return fail("SOURCE_FORMAT: missing archive") };
    let bytes = decode(raw)?;
    if source.get("data-hash") != Some(&hash(&bytes)) {
        return fail("SOURCE_HASH: kept ZIP does not match its hash");
    }
    if source.attributes.iter().any(|a| !matches!(a.0, "type" | "data-hash")) {
        return fail("SOURCE_FORMAT: unexpected archive attribute");
    }
    let archive = Package::open(&bytes)?;
    let Some(first) = archive.text(FIRST)? else { return fail("SOURCE_FORMAT: missing baseline") };
    let baseline_xml = first + "</html>";
    let baseline = aim::parse(&baseline_xml)?;
    let Some(before) = baseline.elements().next().filter(|e| e.tag == "html") else {
        return fail("SOURCE_FORMAT: missing baseline html");
    };
    let Some(old) = before.elements().find(|e| e.tag == "main") else {
        return fail("SOURCE_FORMAT: missing baseline main");
    };
    let Some(new) = body.elements().find(|e| e.tag == "main") else {
        return fail("SOURCE_FORMAT: missing main");
    };
    if html.attributes != before.attributes
        || head.attributes.len() + body.attributes.len() != 0
        || head
            .elements()
            .filter(|e| !generated_meta(e))
            .ne(before.elements().filter(|e| e.tag != "main"))
        || body.elements().any(|e| !std::ptr::eq(e, new) && !std::ptr::eq(e, source))
        || old.attributes != new.attributes
    {
        return fail("SOURCE_DEPENDENCY: edited document metadata, styles or body parts");
    }
    let main = document_part(&archive)?;
    let Some(xml) = archive.text(&main)? else {
        return fail("SOURCE_FORMAT: missing Word main part");
    };
    let doc = Document::parse(&xml)?;
    crate::ledger::Ledger::of(&doc)?;
    let ranges: Vec<_> = original_blocks(&doc).into_iter().map(|(_, n)| n).collect();
    let original = archive
        .text(MANIFEST)?
        .ok_or_else(|| crate::Error("SOURCE_FORMAT: missing manifest".into()))?;
    let Some((_, digest)) = original.split_once(r#""sha256":""#) else {
        return fail("SOURCE_FORMAT: missing original digest");
    };
    let Some((digest, _)) = digest.split_once('"') else {
        return fail("SOURCE_FORMAT: missing original digest");
    };
    if digest.len() != 71
        || !digest.starts_with("sha256:")
        || !digest[7..].bytes().all(|b| b.is_ascii_hexdigit())
    {
        return fail("SOURCE_FORMAT: invalid original digest");
    }
    let mut map = Vec::new();
    let mut result = Vec::new();
    let mut edits = new.elements();
    if old.elements().count() != ranges.len() {
        return fail("SOURCE_MAP: baseline and original block counts differ");
    }
    for (base, node) in old.elements().zip(ranges) {
        let Some(id) = base.get("id") else { return fail("SOURCE_MAP: baseline block has no id") };
        let Some(now) = edits.next().filter(|e| e.get("id") == Some(id)) else {
            return fail("SOURCE_EDIT: blocks were inserted, removed or reordered");
        };
        map.push((id.to_owned(), node.id().get_usize()));
        if base != now {
            let checkpoint = result.len();
            if patch_block(base, now, node, &mut result).is_err() {
                result.truncate(checkpoint);
                let rewritten = rewrite_block(&archive, &main, head, now, node)?;
                result.push((node.range(), rewritten));
            }
        }
    }
    if edits.next().is_some() {
        return fail("SOURCE_EDIT: blocks were inserted");
    }
    if original != manifest(digest, &main, &map) {
        return fail("SOURCE_MAP: manifest differs from the original block order");
    }

    let mut writer = Writer::default();
    let replacement = if result.is_empty() {
        None
    } else {
        let mut changed = Buffer::default();
        let mut at = 0;
        for (range, fix) in &result {
            changed.push_str(&xml[at..range.start]);
            changed.push_str(fix);
            at = range.end;
        }
        changed.push_str(&xml[at..]);
        let changed = changed.finish()?;
        let (mut source_at, mut output_at) = (0, 0);
        for (range, fix) in &result {
            let length = range.start - source_at;
            if changed.get(output_at..output_at + length) != Some(&xml[source_at..range.start]) {
                return fail("PARITY_SOURCE: an untouched XML interval changed");
            }
            output_at += length + fix.len();
            source_at = range.end;
        }
        if changed.get(output_at..) != Some(&xml[source_at..]) {
            return fail("PARITY_SOURCE: trailing untouched XML changed");
        }

        let mut bytes = archive.unpack(
            archive
                .find(&main)
                .ok_or_else(|| crate::Error("SOURCE_FORMAT: missing Word main part".into()))?,
        )?;
        bytes.truncate(if bytes.starts_with(b"\xef\xbb\xbf") { 3 } else { 0 });
        bytes.extend_from_slice(changed.as_bytes());
        Some(bytes)
    };
    for part in archive.parts() {
        if part.name == FIRST || part.name == MANIFEST {
            continue;
        }
        if let Some(bytes) = replacement.as_ref().filter(|_| part.name.eq_ignore_ascii_case(&main))
        {
            writer.add(&part.name, bytes)?;
        } else {
            writer.copy(&archive, part)?;
        }
    }
    Ok(writer.finish())
}

fn rewrite_block(
    archive: &Package,
    main: &str,
    head: &Element,
    new: &Element,
    original: Node,
) -> Result<String> {
    if original.descendants().any(|n| n.is_comment() || n.is_pi()) {
        return fail(
            "SOURCE_UNREPRESENTED: block contains XML comments or processing instructions",
        );
    }
    let (folder, leaf) = main.rsplit_once('/').unwrap_or(("", main));
    let rels_path = if folder.is_empty() {
        format!("_rels/{leaf}.rels")
    } else {
        format!("{folder}/_rels/{leaf}.rels")
    };
    let rels = archive.text(&rels_path)?.unwrap_or_default();
    let styles_path =
        if rels.is_empty() { None } else { crate::word::target(&rels, "/styles", folder)? };
    let styles =
        styles_path.map(|p| archive.text(&p)).transpose()?.flatten().unwrap_or_else(|| {
            "<w:styles xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\"/>"
                .into()
        });
    let word_styles = crate::Styles::in_document(&styles, original.document())?;
    // The block API supplies the namespace bindings; add any original bindings
    // needed by source markup rather than assuming a particular Word prefix.
    let raw = &original.document().input_text()[original.range()];
    let mut standalone = raw.to_owned();
    let close = standalone
        .find('>')
        .ok_or_else(|| crate::Error("SOURCE_XML: missing opening tag".into()))?;
    let mut declarations = String::new();
    for ns in original.namespaces() {
        let name = ns.name().map_or("xmlns".to_owned(), |p| format!("xmlns:{p}"));
        if !standalone[..close].contains(&format!("{name}=")) {
            declarations.push_str(&format!(" {name}=\"{}\"", Xml(ns.uri())));
        }
    }
    let close = if standalone.as_bytes().get(close.wrapping_sub(1)) == Some(&b'/') {
        close - 1
    } else {
        close
    };
    standalone.insert_str(close, &declarations);
    let (_, report) = word_styles.block_with_check(&standalone, "k2ma", false)?;
    if !report.listed.is_empty() || report.lost_text != 0 {
        return fail(format!(
            "SOURCE_UNREPRESENTED: cannot regenerate block without losing {}",
            report.json()
        ));
    }
    let css = head
        .elements()
        .find(|e| e.tag == "style" && e.get("id") == Some("styles"))
        .and_then(|e| e.kids.first())
        .and_then(|k| match k {
            Kid::Text(t) => Some(t.as_ref()),
            _ => None,
        })
        .unwrap_or("");
    let mut generated = crate::Sheet::new(css)?.element_xml(new)?;
    for tag in ["pStyle", "rStyle", "tblStyle"] {
        let prefix = format!("<w:{tag} w:val=\"");
        let mut cursor = 0;
        while let Some(start) = generated[cursor..].find(&prefix) {
            let start = cursor + start + prefix.len();
            let end = start
                + generated[start..]
                    .find('"')
                    .ok_or_else(|| crate::Error("SOURCE_STYLE: broken reference".into()))?;
            let id = &generated[start..end];
            let ids = word_styles.original_ids();
            let mut matches = ids.iter().filter(|(name, _)| name == id);
            let original_id = matches
                .next()
                .ok_or_else(|| crate::Error(format!("SOURCE_STYLE: no original style for {id}")))?;
            if matches.next().is_some() {
                return fail(format!("SOURCE_STYLE: ambiguous original style for {id}"));
            }
            let value = format!("{}", Xml(&original_id.1));
            generated.replace_range(start..end, &value);
            cursor = start + value.len();
        }
    }
    let open =
        generated.find('>').ok_or_else(|| crate::Error("SOURCE_XML: no generated block".into()))?;
    generated.insert_str(
        open,
        &format!(" xmlns:w=\"{}\"", Xml(original.tag_name().namespace().unwrap_or_default())),
    );
    Ok(generated)
}

fn generated_meta(e: &Element) -> bool {
    use crate::tables::{NOTE, POLICY};
    e.tag == "meta"
        && (e.attributes.len() == 1 && e.get("charset") == Some("utf-8")
            || e.attributes.len() == 2
                && (e.get("name") == Some("aim-note") && e.get("content") == Some(NOTE)
                    || e.get("http-equiv") == Some("Content-Security-Policy")
                        && e.get("content") == Some(POLICY)))
}

fn patch_block(
    old: &Element,
    new: &Element,
    original: Node,
    out: &mut Vec<(Range<usize>, String)>,
) -> Result<()> {
    fn compare(old: &Element, new: &Element, before: &mut String, after: &mut String) -> bool {
        if old.tag == "br" && old == new {
            before.push('\n');
            after.push('\n');
            return true;
        }
        if old.tag != new.tag || old.attributes != new.attributes {
            return false;
        }
        match (&old.kids[..], &new.kids[..]) {
            ([], [Kid::Text(text)]) => {
                after.push_str(text);
                return true;
            }
            ([Kid::Text(text)], []) => {
                before.push_str(text);
                return true;
            }
            _ => {}
        }
        old.kids.len() == new.kids.len()
            && old.kids.iter().zip(&new.kids).all(|(a, b)| match (a, b) {
                (Kid::Text(a), Kid::Text(b)) => {
                    before.push_str(a);
                    after.push_str(b);
                    true
                }
                (Kid::Element(a), Kid::Element(b)) => compare(a, b, before, after),
                _ => false,
            })
    }
    let (mut before, mut after) = (String::new(), String::new());
    let id = old.get("id").unwrap_or_default();
    if !compare(old, new, &mut before, &mut after) {
        return fail(format!("SOURCE_EDIT: unsupported change in {id}"));
    }
    if old.tag != "table" {
        return patch_paragraph(original, &before, &after, id, out);
    }
    fn paragraphs<'a, 'i>(e: &'a Element<'i>, out: &mut Vec<&'a Element<'i>>) {
        for child in e.elements() {
            if matches!(child.tag, "p" | "h1" | "h2" | "h3" | "h4" | "h5" | "h6")
                || child.tag == "td"
                    && !child.elements().any(|n| {
                        matches!(n.tag, "p" | "h1" | "h2" | "h3" | "h4" | "h5" | "h6" | "table")
                    })
            {
                out.push(child);
            } else {
                paragraphs(child, out);
            }
        }
    }
    let (mut old_paragraphs, mut new_paragraphs, mut original_paragraphs) =
        (Vec::new(), Vec::new(), Vec::new());
    paragraphs(old, &mut old_paragraphs);
    paragraphs(new, &mut new_paragraphs);
    table_paragraphs(original, &mut original_paragraphs);
    if old_paragraphs.len() != original_paragraphs.len() {
        return fail(format!("SOURCE_EDIT: table paragraphs in {id} cannot be aligned"));
    }
    for ((old, new), node) in
        old_paragraphs.into_iter().zip(new_paragraphs).zip(original_paragraphs)
    {
        if old == new {
            continue;
        }
        before.clear();
        after.clear();
        if !compare(old, new, &mut before, &mut after) {
            return fail(format!("SOURCE_EDIT: unsupported paragraph change in {id}"));
        }
        patch_paragraph(node, &before, &after, id, out)?;
    }
    Ok(())
}

fn patch_paragraph(
    original: Node,
    before: &str,
    after: &str,
    id: &str,
    out: &mut Vec<(Range<usize>, String)>,
) -> Result<()> {
    let runs = word_text_nodes(original);
    let pieces: Vec<_> = runs
        .iter()
        .map(|&n| match n.tag_name().name() {
            "tab" => "\t".to_owned(),
            "br" | "cr" => "\n".to_owned(),
            "softHyphen" => "\u{ad}".to_owned(),
            "noBreakHyphen" => "\u{2011}".to_owned(),
            _ => projected_text(n).0,
        })
        .collect();
    if pieces.concat() != before {
        return fail(format!("SOURCE_EDIT: original text in {id} does not match the baseline"));
    }
    if before == after {
        return Ok(());
    }
    if before.is_empty() && !after.contains(['\n', '\t', '\u{ad}', '\u{2011}']) {
        let raw = &original.document().input_text()[original.range()];
        let run = format!(
            "<w:r xmlns:w=\"{}\"><w:t xml:space=\"preserve\">{}</w:t></w:r>",
            Xml(original.tag_name().namespace().unwrap_or_default()),
            Xml(after)
        );
        if let Some(end) = raw.rfind("</") {
            out.push((original.range(), format!("{}{}{}", &raw[..end], run, &raw[end..])));
        } else if let Some(start) = raw.strip_suffix("/>") {
            let tag = start[1..].split_whitespace().next().unwrap_or("w:p");
            out.push((original.range(), format!("{start}>{run}</{tag}>")));
        } else {
            return fail("SOURCE_XML: cannot locate empty paragraph boundary");
        }
        return Ok(());
    }
    let prefix: usize = before
        .chars()
        .zip(after.chars())
        .take_while(|(a, b)| a == b)
        .map(|(c, _)| c.len_utf8())
        .sum();
    let suffix: usize = before[prefix..]
        .chars()
        .rev()
        .zip(after[prefix..].chars().rev())
        .take_while(|(a, b)| a == b)
        .map(|(c, _)| c.len_utf8())
        .sum();
    let change_end = before.len() - suffix;
    let inserted = &after[prefix..after.len() - suffix];
    if inserted.contains(['\n', '\t', '\u{ad}', '\u{2011}']) {
        return fail(format!("SOURCE_EDIT: special-character edit in {id}"));
    }

    let mut at = 0;
    let mut wrote = false;
    for (n, text) in runs.into_iter().zip(pieces) {
        let end = at + text.len();
        let inserted_here =
            prefix == change_end && at <= prefix && (prefix < end || end == before.len());
        let touched = at < change_end && end > prefix || !wrote && inserted_here;
        if touched {
            if !matches!(n.tag_name().name(), "t" | "delText") {
                return fail(format!("SOURCE_EDIT: special-character edit in {id}"));
            }
            let head = if prefix > at { &text[..prefix - at] } else { "" };
            let tail = if change_end < end { &text[change_end - at..] } else { "" };
            let added = if wrote { "" } else { inserted };
            let word = format!("{head}{added}{tail}");
            let old_raw = n.text().unwrap_or_default();
            if n.attributes().any(|a| {
                a.namespace() != Some("http://www.w3.org/XML/1998/namespace") || a.name() != "space"
            }) || n.children().any(|c| !c.is_text())
                || text != old_raw
            {
                return fail(format!(
                    "SOURCE_EDIT: text node in {id} has unsupported markup or whitespace"
                ));
            }
            // A namespace prefix may be declared on the original text element.
            // Reuse its raw opening and closing tags when no space attribute needs adding.
            let bounds = n.range();
            let raw = &n.document().input_text()[bounds.clone()];
            let Some(close) = raw.rfind("</") else {
                return fail(format!("SOURCE_EDIT: empty text node in {id}"));
            };
            let Some(text_start) = n.first_child().map(|c| c.range().start - bounds.start) else {
                return fail(format!("SOURCE_EDIT: empty text node in {id}"));
            };
            let Some(open) = raw[..text_start].rfind('>') else {
                return fail(format!("SOURCE_EDIT: malformed text node in {id}"));
            };
            let preserve = word.starts_with(' ') || word.ends_with(' ');
            let mut start = raw[..open].to_owned();
            if preserve
                && n.attribute(("http://www.w3.org/XML/1998/namespace", "space"))
                    != Some("preserve")
            {
                if let Some(a) = n.attributes().find(|a| a.name() == "space") {
                    let span = a.range_value();
                    start.replace_range(
                        span.start - bounds.start..span.end - bounds.start,
                        "preserve",
                    );
                } else {
                    start.push_str(" xml:space=\"preserve\"");
                }
            }
            out.push((bounds, format!("{start}>{}{}", Xml(&word), &raw[close..])));
            wrote = true;
        }
        at = end;
    }
    if !wrote {
        return fail(format!("SOURCE_EDIT: no original text node in {id}"));
    }
    Ok(())
}

const ALPHABET: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

fn encode(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len().div_ceil(3) * 4);
    for chunk in bytes.chunks(3) {
        let [a, b, c] = [chunk[0], *chunk.get(1).unwrap_or(&0), *chunk.get(2).unwrap_or(&0)];
        out.push(char::from(ALPHABET[usize::from(a >> 2)]));
        out.push(char::from(ALPHABET[usize::from((a & 3) << 4 | b >> 4)]));
        out.push(if chunk.len() > 1 {
            char::from(ALPHABET[usize::from((b & 15) << 2 | c >> 6)])
        } else {
            '='
        });
        out.push(if chunk.len() > 2 { char::from(ALPHABET[usize::from(c & 63)]) } else { '=' });
    }
    out
}

fn decode(value: &str) -> Result<Vec<u8>> {
    let (chunks, tail) = value.as_bytes().as_chunks::<4>();
    if !tail.is_empty() || chunks.len() * 3 > MOST_PACKED + 2 {
        return fail("SOURCE_BASE64: invalid length");
    }
    let mut out = Vec::with_capacity(chunks.len() * 3);
    for (i, &[a, b, c, d]) in chunks.iter().enumerate() {
        let digit = |c| match c {
            b'A'..=b'Z' => Ok(c - b'A'),
            b'a'..=b'z' => Ok(c - b'a' + 26),
            b'0'..=b'9' => Ok(c - b'0' + 52),
            b'+' => Ok(62),
            b'/' => Ok(63),
            _ => fail("SOURCE_BASE64: invalid digit"),
        };
        let (a, b) = (digit(a)?, digit(b)?);
        out.push(a << 2 | b >> 4);
        let last = i + 1 == chunks.len();
        if c == b'=' && d == b'=' && last && b & 15 == 0 {
            break;
        }
        let c = digit(c)?;
        out.push(b << 4 | c >> 2);
        if d == b'=' && last && c & 3 == 0 {
            break;
        }
        out.push(c << 6 | digit(d)?);
    }
    Ok(out)
}
