//! Word files to `.aim` documents and back (spec 0.6).
//!
//! A prototype: paragraphs with runs (bold, italic, underline, size, font, colour, style) and
//! tables (grid, widths, merged cells, borders, shading). Everything else that a file holds is
//! counted and named in the ledger, never left out in silence.
//!
//! ```text
//! cargo test -p aim-word                                                 blocks, damaged files
//! uvx --from maturin==1.17.3 maturin build --release --locked -m python/Cargo.toml     the wheel
//! cargo build --profile wasm -p aim-word-wasm --target wasm32-unknown-unknown     for browsers
//! uv run --with pytest==9.1.1 --with WHEEL pytest tests      whole files, the same bytes in both
//! python3 tools/samples.py FOLDER && node tools/speed_node.mjs MODULE.wasm FOLDER          speed
//! ```
//!
//! Where the specification leaves something open, a comment "Open in the spec" marks the one
//! place that has the answer taken for now.
#![forbid(unsafe_code)]

mod aim;
mod export;
mod ledger;
mod look;
mod package;
mod table;
#[rustfmt::skip] // made by tools/gen_tables.py
mod tables;
mod word;

pub use export::{Left, Sheet, export, listed};
pub use ledger::Report;
pub use word::{Styles, import};

/// Why a file was refused.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Error(pub String);

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for Error {}

impl From<roxmltree::Error> for Error {
    fn from(e: roxmltree::Error) -> Self {
        Self(format!("XML that cannot be read: {e}"))
    }
}

pub(crate) type Result<T> = std::result::Result<T, Error>;

pub(crate) fn fail<T>(why: impl Into<String>) -> Result<T> {
    Err(Error(why.into()))
}
