//! A bounded sink for generated XML. Escaped values use `aim::Xml`.
use crate::{Result, fail};
use std::{fmt, ops::Deref};

pub(crate) trait Output: fmt::Write {
    fn push_str(&mut self, text: &str);
    fn len(&self) -> usize;
    fn truncate(&mut self, len: usize);
}
impl Output for String {
    fn push_str(&mut self, text: &str) {
        String::push_str(self, text);
    }
    fn len(&self) -> usize {
        String::len(self)
    }
    fn truncate(&mut self, len: usize) {
        String::truncate(self, len);
    }
}
#[derive(Default)]
pub(crate) struct Buffer {
    text: String,
    overflow: bool,
}
impl Buffer {
    pub fn finish(self) -> Result<String> {
        if self.overflow { fail("XML_LIMIT: generated XML exceeds 64 MiB") } else { Ok(self.text) }
    }
}
impl From<String> for Buffer {
    fn from(text: String) -> Self {
        let mut out = Self::default();
        out.push_str(&text);
        out
    }
}
impl Output for Buffer {
    fn push_str(&mut self, text: &str) {
        if text.len() > (64 << 20) - self.text.len() {
            self.overflow = true;
        }
        if !self.overflow {
            self.text.push_str(text);
        }
    }
    fn len(&self) -> usize {
        self.text.len()
    }
    fn truncate(&mut self, len: usize) {
        self.text.truncate(len);
    }
}
impl fmt::Write for Buffer {
    fn write_str(&mut self, text: &str) -> fmt::Result {
        self.push_str(text);
        Ok(())
    }
}
impl Deref for Buffer {
    type Target = str;
    fn deref(&self) -> &str {
        &self.text
    }
}
