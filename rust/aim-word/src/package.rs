//! Bounded ZIP32 reading and deterministic writing.
use crate::{Result, fail};
use miniz_oxide::{deflate::compress_to_vec, inflate::decompress_to_vec_with_limit};
use std::{collections::HashSet, ops::Range};

const MOST_FILES: usize = 10_000;
pub const MOST_PACKED: usize = 128 << 20;
const MOST_BYTES: usize = 256 << 20;
const MOST_TOTAL: usize = 512 << 20;

pub struct Package<'a> {
    data: &'a [u8],
    parts: Vec<Part>,
}

pub struct Part {
    pub name: String,
    pub size: usize,
    method: u16,
    crc: u32,
    range: Range<usize>,
}

fn number(data: &[u8], at: usize, bytes: usize) -> Option<usize> {
    let raw = data.get(at..at.checked_add(bytes)?)?;
    Some(raw.iter().rev().fold(0, |n, b| n << 8 | usize::from(*b)))
}

fn valid_name(name: &str) -> bool {
    !name.is_empty()
        && !name.starts_with('/')
        && !name.contains(['\\', ':', '\0'])
        && !name.split('/').any(|segment| matches!(segment, "." | ".."))
}

impl<'a> Package<'a> {
    pub fn open(data: &'a [u8]) -> Result<Self> {
        if data.len() > MOST_PACKED {
            return fail("ZIP_LIMIT: compressed package exceeds the limit");
        }
        if data.starts_with(b"\xd0\xcf\x11\xe0") {
            return fail("ZIP_OLE: an old .doc file, or a password");
        }
        let Some(parts) = Self::directory(data) else {
            return fail("ZIP_DIRECTORY: not a ZIP package, or a damaged one");
        };
        if parts.len() > MOST_FILES
            || parts.iter().any(|p| p.size > MOST_BYTES)
            || parts.iter().map(|p| p.size as u64).sum::<u64>() > MOST_TOTAL as u64
        {
            return fail("ZIP_LIMIT: unpacked package exceeds the limit");
        }
        Ok(Self { data, parts })
    }

    fn directory(data: &[u8]) -> Option<Vec<Part>> {
        let from = data.len().saturating_sub(22 + 0xffff);
        let end = (from..data.len().checked_sub(21)?).rev().find(|&i| {
            data.get(i..i + 4) == Some(b"PK\x05\x06")
                && number(data, i + 20, 2) == Some(data.len() - i - 22)
        })?;
        if number(data, end + 4, 4)? != 0 {
            return None;
        }
        let (count, mut at) = (number(data, end + 10, 2)?, number(data, end + 16, 4)?);
        if number(data, end + 8, 2)? != count || at.checked_add(number(data, end + 12, 4)?)? != end
        {
            return None;
        }
        let dir = at;
        let mut parts = Vec::new();
        let mut names = HashSet::new();
        let mut ranges = Vec::new();
        for _ in 0..count {
            let header = data.get(at..at.checked_add(46)?)?;
            if !header.starts_with(b"PK\x01\x02")
                || number(header, 8, 2)? & 0x2041 != 0
                || number(header, 34, 2)? != 0
            {
                return None;
            }
            let packed = number(header, 20, 4)?;
            let size = number(header, 24, 4)?;
            let method = number(header, 10, 2)? as u16;
            let mut after = at + 46;
            let name_len = number(header, 28, 2)?;
            let raw_name = data.get(after..after + name_len)?;
            let name = std::str::from_utf8(raw_name).ok()?;
            if !valid_name(name) || !names.insert(name.to_ascii_lowercase()) {
                return None;
            }
            after += name_len + number(header, 30, 2)? + number(header, 32, 2)?;
            let local = number(header, 42, 4)?;
            let start = data.get(local..local.checked_add(30)?)?;
            if !start.starts_with(b"PK\x03\x04")
                || number(start, 6, 2)? != number(header, 8, 2)?
                || number(start, 8, 2)? != usize::from(method)
                || number(start, 26, 2)? != name_len
                || data.get(local + 30..local + 30 + name_len)? != raw_name
            {
                return None;
            }
            let first = local + 30 + name_len + number(start, 28, 2)?;
            let last = first.checked_add(packed)?;
            if last > dir {
                return None;
            }
            ranges.push((local, last));
            parts.push(Part {
                name: name.to_owned(),
                method,
                crc: number(header, 16, 4)? as u32,
                size,
                range: first..last,
            });
            at = after;
        }
        ranges.sort_unstable();
        (at == end && ranges.windows(2).all(|p| p[0].1 <= p[1].0)).then_some(parts)
    }

    pub fn parts(&self) -> &[Part] {
        &self.parts
    }

    pub fn find(&self, name: &str) -> Option<&Part> {
        self.parts.iter().find(|p| p.name.eq_ignore_ascii_case(name))
    }

    pub fn text(&self, name: &str) -> Result<Option<String>> {
        let Some(part) = self.find(name) else { return Ok(None) };
        let mut bytes = self.unpack(part)?;
        if bytes.starts_with(b"\xef\xbb\xbf") {
            bytes.drain(..3);
        }
        String::from_utf8(bytes).map(Some).map_err(|_| crate::Error(format!("ZIP_UTF8: {name}")))
    }

    pub fn unpack(&self, part: &Part) -> Result<Vec<u8>> {
        let raw = &self.data[part.range.clone()];
        let bytes = match part.method {
            0 if raw.len() == part.size => Some(raw.to_vec()),
            8 => decompress_to_vec_with_limit(raw, part.size).ok(),
            0 => None,
            _ => return fail(format!("ZIP_METHOD: {}", part.name)),
        };
        bytes
            .filter(|b| b.len() == part.size && crc32(b) == part.crc)
            .ok_or_else(|| crate::Error(format!("ZIP_ENTRY: damaged part {}", part.name)))
    }
}

/// Writes the same package on each platform. Copying an entry validates its decoded bytes
/// while retaining its original compressed payload.
#[derive(Default)]
pub struct Writer {
    out: Vec<u8>,
    directory: Vec<u8>,
    names: HashSet<String>,
    total: usize,
}

impl Writer {
    pub fn add(&mut self, name: &str, contents: &[u8]) -> Result<()> {
        self.reserve_part(name, contents.len())?;
        self.write(name, contents.len(), 8, crc32(contents), &compress_to_vec(contents, 6))
    }

    pub fn copy(&mut self, from: &Package, part: &Part) -> Result<()> {
        self.reserve_part(&part.name, part.size)?;
        from.unpack(part)?;
        self.write(&part.name, part.size, part.method, part.crc, &from.data[part.range.clone()])
    }

    fn reserve_part(&mut self, name: &str, size: usize) -> Result<()> {
        if name.len() > u16::MAX as usize || !valid_name(name) {
            return fail("ZIP_NAME: invalid part name");
        }
        if size > MOST_BYTES || size > MOST_TOTAL - self.total || self.names.len() >= MOST_FILES {
            return fail("ZIP_LIMIT: unpacked output exceeds the limit");
        }
        if !self.names.insert(name.to_ascii_lowercase()) {
            return fail(format!("ZIP_NAME: duplicate part {name}"));
        }
        self.total += size;
        Ok(())
    }

    fn write(
        &mut self,
        name: &str,
        size: usize,
        method: u16,
        crc: u32,
        packed: &[u8],
    ) -> Result<()> {
        if self.out.len() + self.directory.len() + name.len() * 2 + 98 + packed.len() > MOST_PACKED
        {
            return fail("ZIP_LIMIT: compressed output exceeds the limit");
        }
        let at = self.out.len() as u32;
        let mut head = Vec::new();
        for n in [20u16, 0x0800, method, 0, 0x21] {
            head.extend(n.to_le_bytes());
        }
        for n in [crc, packed.len() as u32, size as u32] {
            head.extend(n.to_le_bytes());
        }
        head.extend((name.len() as u16).to_le_bytes());
        head.extend([0, 0]);
        self.out.extend(b"PK\x03\x04");
        self.out.extend(&head);
        self.out.extend(name.as_bytes());
        self.out.extend(packed);
        self.directory.extend(b"PK\x01\x02\x14\x00");
        self.directory.extend(&head);
        self.directory.extend([0; 10]);
        self.directory.extend(at.to_le_bytes());
        self.directory.extend(name.as_bytes());
        Ok(())
    }

    pub fn finish(mut self) -> Vec<u8> {
        let at = self.out.len() as u32;
        let count = (self.names.len() as u16).to_le_bytes();
        self.out.extend(&self.directory);
        self.out.extend(b"PK\x05\x06\0\0\0\0");
        self.out.extend(count);
        self.out.extend(count);
        self.out.extend((self.directory.len() as u32).to_le_bytes());
        self.out.extend(at.to_le_bytes());
        self.out.extend([0, 0]);
        self.out
    }
}

pub fn pack(parts: &[(&str, &str)]) -> Result<Vec<u8>> {
    let mut writer = Writer::default();
    for (name, text) in parts {
        writer.add(name, text.as_bytes())?;
    }
    Ok(writer.finish())
}

const CRC: [u32; 256] = {
    let mut table = [0; 256];
    let mut i = 0;
    while i < 256 {
        let (mut c, mut bit) = (i as u32, 0);
        while bit < 8 {
            c = if c & 1 == 1 { c >> 1 ^ 0xedb8_8320 } else { c >> 1 };
            bit += 1;
        }
        table[i] = c;
        i += 1;
    }
    table
};

fn crc32(bytes: &[u8]) -> u32 {
    !bytes.iter().fold(!0, |c, b| c >> 8 ^ CRC[(c as u8 ^ b) as usize])
}

/// The first digits of the fractions of the square or cube roots of the first primes, which is
/// where SHA-256 takes its constants from.
const fn roots<const N: usize>(cube: bool) -> [u32; N] {
    let (mut out, mut found, mut n) = ([0; N], 0, 2u128);
    while found < N {
        let (mut prime, mut d) = (true, 2);
        while d * d <= n {
            prime = prime && !n.is_multiple_of(d);
            d += 1;
        }
        if prime {
            // the root of n in units of 2^-32, bit by bit
            let (mut root, mut bit) = (0u128, 1u128 << 37);
            while bit > 0 {
                let next = root + bit;
                let fits =
                    if cube { next * next * next <= n << 96 } else { next * next <= n << 64 };
                if fits {
                    root = next;
                }
                bit >>= 1;
            }
            out[found] = root as u32;
            found += 1;
        }
        n += 1;
    }
    out
}

const START: [u32; 8] = roots(false);
const ROUNDS: [u32; 64] = roots(true);

/// SHA-256 (FIPS 180-4).
pub fn sha256(bytes: &[u8]) -> [u8; 32] {
    let mut state = START;
    let (blocks, rest) = bytes.as_chunks::<64>();
    let mut last = rest.to_vec();
    last.push(0x80);
    last.resize(if last.len() > 56 { 120 } else { 56 }, 0);
    last.extend((bytes.len() as u64 * 8).to_be_bytes());
    for block in blocks.iter().chain(last.as_chunks().0) {
        let mut w = [0u32; 64];
        for (word, raw) in w.iter_mut().zip(block.as_chunks::<4>().0) {
            *word = u32::from_be_bytes(*raw);
        }
        for i in 16..64 {
            let (a, b) = (w[i - 15], w[i - 2]);
            let a = a.rotate_right(7) ^ a.rotate_right(18) ^ a >> 3;
            let b = b.rotate_right(17) ^ b.rotate_right(19) ^ b >> 10;
            w[i] = w[i - 16].wrapping_add(a).wrapping_add(w[i - 7]).wrapping_add(b);
        }
        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h] = state;
        for (w, k) in w.iter().zip(ROUNDS) {
            let s = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let one = h.wrapping_add(s).wrapping_add(e & f ^ !e & g);
            let one = one.wrapping_add(k).wrapping_add(*w);
            let s = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let two = s.wrapping_add(a & b ^ a & c ^ b & c);
            (h, g, f, e) = (g, f, e, d.wrapping_add(one));
            (d, c, b, a) = (c, b, a, one.wrapping_add(two));
        }
        for (s, n) in state.iter_mut().zip([a, b, c, d, e, f, g, h]) {
            *s = s.wrapping_add(n);
        }
    }
    let mut out = [0; 32];
    for (to, word) in out.as_chunks_mut().0.iter_mut().zip(state) {
        *to = word.to_be_bytes();
    }
    out
}

#[cfg(test)]
mod tests {
    #![allow(clippy::unwrap_used)]
    use super::*;

    #[test]
    fn stored_entry_must_fit_the_unpacked_budget() {
        let mut writer = Writer::default();
        writer.reserve_part("a", 1).unwrap();
        writer.write("a", 1, 0, crc32(b"x"), b"x").unwrap();
        let mut zip = writer.finish();
        let at = zip.windows(4).position(|w| w == b"PK\x01\x02").unwrap();
        zip[at + 24..at + 28].copy_from_slice(&((MOST_BYTES + 1) as u32).to_le_bytes());
        assert!(matches!(Package::open(&zip), Err(e) if e.0.starts_with("ZIP_LIMIT:")));
    }

    #[test]
    fn aggregate_budget_applies_to_every_part() {
        let mut writer = Writer::default();
        for n in ["a", "b", "c"] {
            writer.reserve_part(n, 1).unwrap();
            writer.write(n, 1, 0, 0, b"x").unwrap();
        }
        let mut zip = writer.finish();
        for i in
            (0..zip.len() - 28).filter(|&i| &zip[i..i + 4] == b"PK\x01\x02").collect::<Vec<_>>()
        {
            zip[i + 24..i + 28].copy_from_slice(&(MOST_BYTES as u32).to_le_bytes());
        }
        assert!(matches!(Package::open(&zip), Err(e) if e.0.starts_with("ZIP_LIMIT:")));
    }
}
