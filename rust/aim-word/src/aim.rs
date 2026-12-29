//! The markup of `.aim`: escapes, a small reader for elements and one for the style block.
use crate::{Result, fail};
use std::{borrow::Cow, fmt::Write};

/// How deep elements may stand in each other, here and in Word XML.
pub const DEEPEST: usize = 200;
pub const MOST_SOURCE: usize = 256 << 20;
const VOID: [&str; 4] = ["br", "col", "hr", "meta"];

// ---------------------------------------------------------------- writing

fn unseen(c: char) -> bool {
    matches!(c, '\u{200b}'..='\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2060}'..='\u{2069}' | '\u{feff}' | '\u{fffc}')
}

/// Characters that a `.aim` file cannot hold; XML allows some of them.
pub fn forbidden(c: char) -> bool {
    matches!(c, '\0'..='\x08' | '\x0b'..='\x1f' | '\x7f'..='\u{9f}')
}

pub fn text(text: &str, out: &mut String) {
    let mut from = 0;
    for (at, c) in text.char_indices() {
        let name = match c {
            '&' => "&amp;",
            '<' => "&lt;",
            '>' => "&gt;",
            '\u{a0}' => "&nbsp;",
            '\u{ad}' => "&shy;",
            c if unseen(c) => "",
            _ => continue,
        };
        out.push_str(&text[from..at]);
        out.push_str(name);
        if name.is_empty() {
            let _ = write!(out, "&#x{:x};", c as u32);
        }
        from = at + c.len_utf8();
    }
    out.push_str(&text[from..]);
}

/// ` name="value"`, in single quotes when only that saves an escape.
pub fn attribute(name: &str, value: &str, out: &mut String) {
    let quote = if value.contains('"') && !value.contains('\'') { '\'' } else { '"' };
    let _ = write!(out, " {name}={quote}");
    for c in value.chars() {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '\u{a0}' => out.push_str("&nbsp;"),
            '\u{ad}' => out.push_str("&shy;"),
            '\n' => out.push_str("&#10;"),
            '\t' => out.push_str("&#9;"),
            '"' if quote == '"' => out.push_str("&quot;"),
            c if unseen(c) => drop(write!(out, "&#x{:x};", c as u32)),
            c => out.push(c),
        }
    }
    out.push(quote);
}

/// A text in the style block, in double quotes.
pub fn string(text: &str) -> String {
    let safe = text.replace('\\', "\\\\").replace('"', "\\\"").replace('<', "\\3c ");
    format!("\"{safe}\"")
}

pub fn family(name: &str) -> Cow<'_, str> {
    let word = name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-');
    if word && name.starts_with(|c: char| c.is_ascii_alphabetic()) {
        name.into()
    } else {
        string(name).into()
    }
}

pub fn css_text(value: &str) -> Option<String> {
    if value.len() > 4096 {
        return None;
    }
    let mut inner = match value.strip_prefix('"') {
        Some(quoted) => quoted.strip_suffix('"')?,
        None => {
            return (class_name(value)
                || value.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-'))
            .then(|| value.to_owned());
        }
    };
    let mut out = String::new();
    while let Some(c) = inner.chars().next() {
        inner = &inner[c.len_utf8()..];
        match c {
            '\\' if inner.starts_with("3c ") => {
                out.push('<');
                inner = &inner[3..];
            }
            '\\' if inner.starts_with(['"', '\\']) => {
                out.push(char::from(inner.as_bytes()[0]));
                inner = &inner[1..];
            }
            '\\' | '"' | '<' | '\t' | '\n' => return None,
            c if forbidden(c) || !xml_char(c) => return None,
            c => out.push(c),
        }
    }
    Some(out)
}

pub fn class_name(value: &str) -> bool {
    value.starts_with(char::is_alphabetic) && value.chars().all(|c| c.is_alphanumeric() || c == '-')
}

fn xml_char(c: char) -> bool {
    !matches!(c, '\u{fffe}' | '\u{ffff}')
}

/// Text as Word XML has it, in an element or an attribute.
pub struct Xml<'a>(pub &'a str);

impl std::fmt::Display for Xml<'_> {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        let mut from = 0;
        for (at, b) in self.0.bytes().enumerate() {
            let name = match b {
                b'&' => "&amp;",
                b'<' => "&lt;",
                b'>' => "&gt;",
                b'"' => "&quot;",
                _ => continue,
            };
            f.write_str(&self.0[from..at])?;
            f.write_str(name)?;
            from = at + 1;
        }
        f.write_str(&self.0[from..])
    }
}

// ---------------------------------------------------------------- reading

#[derive(Debug, PartialEq, Eq)]
pub struct Element<'a> {
    pub tag: &'a str,
    pub attributes: Vec<(&'a str, Cow<'a, str>)>,
    pub kids: Vec<Kid<'a>>,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Kid<'a> {
    Text(Cow<'a, str>),
    Element(Element<'a>),
}

impl<'a> Element<'a> {
    pub fn get(&self, name: &str) -> Option<&str> {
        self.attributes.iter().find(|a| a.0 == name).map(|a| &*a.1)
    }

    pub fn elements(&self) -> impl Iterator<Item = &Element<'a>> {
        self.kids.iter().filter_map(|k| match k {
            Kid::Element(e) => Some(e),
            Kid::Text(_) => None,
        })
    }

    pub fn declarations(&self) -> Vec<(&str, &str)> {
        self.get("style").map(declarations).unwrap_or_default()
    }

    pub fn number(&self, name: &str) -> usize {
        self.get(name).and_then(|v| v.parse().ok()).filter(|n| (1..=1000).contains(n)).unwrap_or(1)
    }
}

/// The elements of a file or a piece of one, without its doctype.
pub fn parse(source: &str) -> Result<Element<'_>> {
    if source.len() > MOST_SOURCE {
        return fail("AIM_LIMIT: input exceeds the file limit");
    }
    if let Some(c) = source.chars().find(|&c| forbidden(c) || !xml_char(c)) {
        return fail(format!("AIM_CHARACTER: U+{:04X}", c as u32));
    }
    let mut open = vec![Element { tag: "", attributes: vec![], kids: vec![] }];
    let mut at = 0;
    while let Some(rest) = source.get(at..).filter(|r| !r.is_empty()) {
        let Some(top) = open.last_mut() else { return fail("AIM_PARSE: an end tag too many") };
        if !rest.starts_with('<') {
            let end = rest.find('<').unwrap_or(rest.len());
            let text = unescape(&rest[..end])?;
            if matches!(
                top.tag,
                "" | "html"
                    | "head"
                    | "body"
                    | "main"
                    | "table"
                    | "tr"
                    | "thead"
                    | "tbody"
                    | "tfoot"
                    | "colgroup"
            ) && !text.trim().is_empty()
            {
                return fail(format!("AIM_TEXT: text outside a text container <{}>", top.tag));
            }
            top.kids.push(Kid::Text(text));
            at += end;
        } else if rest.starts_with("<!--") {
            return fail("AIM_PARSE: a comment, which the format does not have");
        } else if rest.starts_with("<!") {
            if at != 0 || !rest.starts_with("<!doctype html>") {
                return fail("AIM_DECLARATION: only the initial HTML doctype is allowed");
            }
            at += "<!doctype html>".len();
        } else if let Some(name) = rest.strip_prefix("</") {
            let Some(end) = name.find('>') else {
                return fail("AIM_PARSE: an end tag that does not end");
            };
            let done = open.pop().filter(|e| e.tag == &name[..end]);
            match (done, open.last_mut()) {
                (Some(done), Some(above)) => above.kids.push(Kid::Element(done)),
                _ => return fail(format!("AIM_PARSE: </{}> closes nothing", &name[..end])),
            }
            at += end + 3;
        } else {
            let (mut element, length, closed) = tag(rest)?;
            at += length;
            if matches!(element.tag, "style" | "script") {
                let close = format!("</{}>", element.tag);
                let Some(end) = source[at..].find(&close) else {
                    return fail(format!("AIM_PARSE: <{}> does not end", element.tag));
                };
                element.kids.push(Kid::Text(source[at..at + end].into()));
                at += end + close.len();
                top.kids.push(Kid::Element(element));
            } else if closed || VOID.contains(&element.tag) {
                top.kids.push(Kid::Element(element));
            } else if open.len() > DEEPEST {
                return fail("AIM_PARSE: elements nested too deeply");
            } else {
                open.push(element);
            }
        }
    }
    match (open.pop(), open.last()) {
        (Some(root), None) => Ok(root),
        (Some(inner), _) => fail(format!("AIM_PARSE: <{}> does not end", inner.tag)),
        _ => fail("AIM_PARSE: an end tag too many"),
    }
}

/// An open tag: the element, its length, and whether it ends with `/>`.
fn tag(rest: &str) -> Result<(Element<'_>, usize, bool)> {
    let bytes = rest.as_bytes();
    let word = |from: usize, stops: &[u8]| {
        bytes[from..].iter().position(|b| stops.contains(b)).map_or(bytes.len(), |n| from + n)
    };
    let mut at = word(1, b" \t\n/>");
    let mut element = Element { tag: &rest[1..at], attributes: vec![], kids: vec![] };
    if element.tag.is_empty() {
        return fail("AIM_PARSE: a `<` that begins no tag");
    }
    loop {
        match bytes.get(at) {
            Some(b' ' | b'\t' | b'\n') => at += 1,
            Some(b'>') => return Ok((element, at + 1, false)),
            Some(b'/') if bytes.get(at + 1) == Some(&b'>') => return Ok((element, at + 2, true)),
            Some(b'/' | b'"' | b'\'' | b'=') | None => {
                return fail(format!("AIM_PARSE: <{}> has a broken tag", element.tag));
            }
            Some(_) => {
                let end = word(at, b" \t\n/>=");
                let (name, mut value) = (&rest[at..end], Cow::Borrowed(""));
                at = end;
                if bytes.get(at) == Some(&b'=') {
                    let quote = bytes.get(at + 1).filter(|q| matches!(q, b'"' | b'\''));
                    let Some(quote) = quote else {
                        return fail(format!("AIM_PARSE: {name} has no quotes"));
                    };
                    let end = word(at + 2, &[*quote]);
                    if end == bytes.len() {
                        return fail(format!("AIM_PARSE: {name} does not end"));
                    }
                    value = unescape(&rest[at + 2..end])?;
                    at = end + 1;
                }
                if element.attributes.iter().any(|(key, _)| *key == name) {
                    return fail(format!("AIM_ATTRIBUTE: duplicate {name} on <{}>", element.tag));
                }
                element.attributes.push((name, value));
            }
        }
    }
}

fn unescape(text: &str) -> Result<Cow<'_, str>> {
    if !text.contains('&') {
        return Ok(text.into());
    }
    let mut parts = text.split('&');
    let mut out = String::from(parts.next().unwrap_or_default());
    for part in parts {
        let Some((name, rest)) = part.split_once(';') else { return fail("AIM_PARSE: a bare `&`") };
        let code = name.strip_prefix('#').map(|n| match n.strip_prefix('x') {
            Some(digits) => u32::from_str_radix(digits, 16),
            None => n.parse(),
        });
        let c = match (name, code) {
            ("amp", _) => Some('&'),
            ("lt", _) => Some('<'),
            ("gt", _) => Some('>'),
            ("quot", _) => Some('"'),
            ("nbsp", _) => Some('\u{a0}'),
            ("shy", _) => Some('\u{ad}'),
            (_, Some(Ok(n))) => char::from_u32(n).filter(|c| !forbidden(*c) && xml_char(*c)),
            _ => None,
        };
        let Some(c) = c else { return fail(format!("AIM_PARSE: &{name}; is not known")) };
        out.push(c);
        out.push_str(rest);
    }
    Ok(out.into())
}

// ------------------------------------------------------------ the style block

/// The place of the first of `stops` outside double quotes.
fn outside(text: &str, stops: &[u8]) -> Option<usize> {
    let (mut quoted, mut escaped) = (false, false);
    text.bytes().position(|b| {
        let stop = !quoted && stops.contains(&b);
        quoted ^= b == b'"' && !escaped;
        escaped = b == b'\\' && !escaped;
        stop
    })
}

pub fn declarations(text: &str) -> Vec<(&str, &str)> {
    let (mut out, mut rest) = (Vec::new(), text);
    while !rest.is_empty() {
        let end = outside(rest, b";").unwrap_or(rest.len());
        let declaration = rest[..end].trim();
        if !declaration.is_empty() {
            let (name, value) = declaration.split_once(':').unwrap_or((declaration, ""));
            out.push((name.trim(), value.trim()));
        }
        rest = rest.get(end + 1..).unwrap_or_default();
    }
    out
}

/// The rules between two braces or in the whole block: what stands before `{`, and what inside.
pub fn rules(text: &str) -> Result<Vec<(&str, &str)>> {
    let (mut out, mut rest) = (Vec::new(), text.trim());
    while !rest.is_empty() {
        let Some(open) = outside(rest, b"{") else {
            return fail("AIM_PARSE: styles: a rule without `{`");
        };
        let (mut depth, mut end) = (1, open + 1);
        while depth > 0 {
            let Some(next) = outside(&rest[end..], b"{}") else {
                return fail("AIM_PARSE: styles: a rule that does not end");
            };
            depth = if rest.as_bytes()[end + next] == b'{' { depth + 1 } else { depth - 1 };
            end += next + 1;
        }
        out.push((rest[..open].trim(), &rest[open + 1..end - 1]));
        rest = rest[end..].trim_start();
    }
    Ok(out)
}
