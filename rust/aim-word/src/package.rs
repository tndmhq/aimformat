//! The ZIP container of a Word file: read with limits, written the same way on every machine.
use crate::{Result, fail};
use miniz_oxide::{deflate::compress_to_vec, inflate::decompress_to_vec_with_limit};

const MOST_FILES: usize = 10_000;
const MOST_BYTES: usize = 256 << 20; // unpacked, of one part

pub struct Package<'a> {
    data: &'a [u8],
    parts: Vec<Part>,
}

pub struct Part {
    pub name: String,
    pub size: usize,
    method: u16,
    packed: usize,
    crc: u32,
    at: usize,
}

fn number(data: &[u8], at: usize, bytes: usize) -> Option<usize> {
    let raw = data.get(at..at.checked_add(bytes)?)?;
    Some(raw.iter().rev().fold(0, |n, b| n << 8 | usize::from(*b)))
}

impl<'a> Package<'a> {
    pub fn open(data: &'a [u8]) -> Result<Self> {
        match Self::directory(data) {
            Some(parts) if parts.len() <= MOST_FILES => Ok(Self { data, parts }),
            Some(_) => fail("too many files in the package"),
            None if data.starts_with(b"\xd0\xcf\x11\xe0") => {
                fail("an old .doc file, or a password")
            }
            None => fail("not a ZIP package, or a damaged one"),
        }
    }

    fn directory(data: &[u8]) -> Option<Vec<Part>> {
        let from = data.len().saturating_sub(22 + 0xffff);
        let end = from + data.get(from..)?.windows(4).rposition(|w| w == b"PK\x05\x06")?;
        let (count, mut at) = (number(data, end + 10, 2)?, number(data, end + 16, 4)?);
        let mut parts = Vec::new();
        for _ in 0..count {
            if data.get(at..at + 4)? != b"PK\x01\x02" || number(data, at + 8, 2)? & 1 == 1 {
                return None; // damaged, or encrypted
            }
            let name = data.get(at + 46..at + 46 + number(data, at + 28, 2)?)?;
            parts.push(Part {
                name: String::from_utf8_lossy(name).into_owned(),
                method: number(data, at + 10, 2)? as u16,
                crc: number(data, at + 16, 4)? as u32,
                packed: number(data, at + 20, 4)?,
                size: number(data, at + 24, 4)?,
                at: number(data, at + 42, 4)?,
            });
            at += 46 + name.len() + number(data, at + 30, 2)? + number(data, at + 32, 2)?;
        }
        Some(parts)
    }

    pub fn parts(&self) -> &[Part] {
        &self.parts
    }

    /// A part as text; `None` when the package has no such part.
    pub fn text(&self, name: &str) -> Result<Option<String>> {
        let Some(part) = self.parts.iter().find(|p| p.name.eq_ignore_ascii_case(name)) else {
            return Ok(None);
        };
        let Some(bytes) = self.unpack(part) else {
            return fail(format!("{name}: damaged, or larger than the limit"));
        };
        let bytes = bytes.strip_prefix(b"\xef\xbb\xbf").map(<[u8]>::to_vec).unwrap_or(bytes);
        match String::from_utf8(bytes) {
            Ok(text) => Ok(Some(text)),
            Err(_) => fail(format!("{name}: not UTF-8")),
        }
    }

    fn unpack(&self, part: &Part) -> Option<Vec<u8>> {
        let skip = 30 + number(self.data, part.at + 26, 2)? + number(self.data, part.at + 28, 2)?;
        let from = part.at + skip;
        let raw = self.data.get(from..from.checked_add(part.packed)?)?;
        let bytes = match part.method {
            0 => raw.to_vec(),
            8 if part.size <= MOST_BYTES => decompress_to_vec_with_limit(raw, part.size).ok()?,
            _ => return None,
        };
        (bytes.len() == part.size && crc32(&bytes) == part.crc).then_some(bytes)
    }
}

/// A package from its parts. No time and no name of a system goes in, so the same parts give the
/// same bytes everywhere.
pub fn pack(parts: &[(&str, &str)]) -> Vec<u8> {
    let (mut out, mut directory) = (Vec::new(), Vec::new());
    for (name, text) in parts {
        let (packed, at) = (compress_to_vec(text.as_bytes(), 6), out.len() as u32);
        let mut head = Vec::new();
        for n in [20u16, 0x0800, 8, 0, 0x21] {
            head.extend(n.to_le_bytes()); // version, UTF-8 names, deflate, 00:00, 1 January 1980
        }
        for n in [crc32(text.as_bytes()), packed.len() as u32, text.len() as u32] {
            head.extend(n.to_le_bytes());
        }
        head.extend((name.len() as u16).to_le_bytes());
        head.extend([0, 0]);
        out.extend(b"PK\x03\x04");
        out.extend(&head);
        out.extend(name.as_bytes());
        out.extend(packed);
        directory.extend(b"PK\x01\x02\x14\x00");
        directory.extend(&head);
        directory.extend([0; 10]); // no comment, first disk, no attributes
        directory.extend(at.to_le_bytes());
        directory.extend(name.as_bytes());
    }
    let (at, count) = (out.len() as u32, (parts.len() as u16).to_le_bytes());
    out.extend(&directory);
    out.extend(b"PK\x05\x06\0\0\0\0");
    out.extend([count, count].concat());
    out.extend((directory.len() as u32).to_le_bytes());
    out.extend(at.to_le_bytes());
    out.extend([0, 0]);
    out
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
