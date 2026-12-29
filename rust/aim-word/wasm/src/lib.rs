//! The converter for browsers, over plain numbers: no generated glue, nothing imported.
//!
//! `js/aim-word.mjs` is the other side. A caller asks for room with `room`, writes its bytes
//! there and calls a function with the place and the length. Each function takes the room back,
//! answers 0, or 1 when it refused, and leaves its two results where `result` finds them.
use std::cell::RefCell;

thread_local! {
    static RESULTS: RefCell<[Vec<u8>; 2]> = RefCell::default();
    static SHEET: RefCell<aim_word::Sheet> = RefCell::default();
    static STYLES: RefCell<aim_word::Styles> = RefCell::default();
}

/// Room for `length` bytes, which the next call takes back.
#[unsafe(no_mangle)]
pub extern "C" fn room(length: usize) -> *mut u8 {
    if length > 256 << 20 {
        return std::ptr::null_mut();
    }
    Box::into_raw(vec![0u8; length].into_boxed_slice()).cast()
}

/// # Safety
/// `at` and `length` are those of one call of `room`, and are used once.
unsafe fn taken(at: *mut u8, length: usize) -> Vec<u8> {
    // SAFETY: the promise above; `room` made the box with this length.
    unsafe { Box::from_raw(std::ptr::slice_from_raw_parts_mut(at, length)) }.into_vec()
}

/// # Safety
/// As [`taken`].
unsafe fn text(at: *mut u8, length: usize) -> Result<String, aim_word::Error> {
    // SAFETY: the promise of this function.
    String::from_utf8(unsafe { taken(at, length) })
        .map_err(|_| aim_word::Error("AIM_UTF8: invalid UTF-8 input".into()))
}

fn leave<E: std::fmt::Display>(result: Result<(Vec<u8>, String), E>) -> u32 {
    let (results, state) = match result {
        Ok((first, second)) => ([first, second.into_bytes()], 0),
        Err(e) => ([e.to_string().into_bytes(), Vec::new()], 1),
    };
    RESULTS.set(results);
    state
}

#[unsafe(no_mangle)]
pub extern "C" fn result(which: usize) -> *const u8 {
    RESULTS.with_borrow(|r| r[which & 1].as_ptr())
}

#[unsafe(no_mangle)]
pub extern "C" fn result_length(which: usize) -> usize {
    RESULTS.with_borrow(|r| r[which & 1].len())
}

/// # Safety
/// The pairs come from `room`, as for all functions below.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn import_docx(at: *mut u8, length: usize) -> u32 {
    // SAFETY: the promise of this function, here and below.
    let data = unsafe { taken(at, length) };
    leave(aim_word::import(&data).map(|(aim, report)| (aim.into_bytes(), report.json())))
}

/// # Safety
/// As [`import_docx`].
#[unsafe(no_mangle)]
pub unsafe extern "C" fn export_docx(at: *mut u8, length: usize) -> u32 {
    let source = unsafe { text(at, length) };
    leave(source.and_then(|source| aim_word::export(&source)))
}

/// Sets the styles for `block_to_word`.
///
/// # Safety
/// As [`import_docx`].
#[unsafe(no_mangle)]
pub unsafe extern "C" fn set_sheet(at: *mut u8, length: usize) -> u32 {
    let styles = unsafe { text(at, length) };
    leave(styles.and_then(|styles| aim_word::Sheet::new(&styles)).map(|sheet| {
        SHEET.set(sheet);
        Default::default()
    }))
}

/// # Safety
/// As [`import_docx`].
#[unsafe(no_mangle)]
pub unsafe extern "C" fn block_to_word(at: *mut u8, length: usize) -> u32 {
    let source = unsafe { text(at, length) };
    let made = source.and_then(|source| SHEET.with_borrow(|s| s.block(&source)));
    leave(made.map(|(xml, left)| (xml.into_bytes(), aim_word::listed(&left))))
}

/// Sets the styles for `block_to_aim`; an empty theme is none.
///
/// # Safety
/// As [`import_docx`].
#[unsafe(no_mangle)]
pub unsafe extern "C" fn set_styles(at: *mut u8, length: usize, to: *mut u8, most: usize) -> u32 {
    let (styles, theme) = unsafe { (text(at, length), text(to, most)) };
    let made = styles.and_then(|styles| {
        let theme = theme?;
        aim_word::Styles::new(&styles, Some(&*theme).filter(|t| !t.is_empty()))
    });
    leave(made.map(|styles| {
        STYLES.set(styles);
        Default::default()
    }))
}

/// # Safety
/// As [`import_docx`].
#[unsafe(no_mangle)]
pub unsafe extern "C" fn block_to_aim(
    at: *mut u8,
    length: usize,
    id: *mut u8,
    most: usize,
    check: u32,
) -> u32 {
    let (xml, id) = unsafe { (text(at, length), text(id, most)) };
    let made = xml.and_then(|xml| {
        let id = id?;
        STYLES.with_borrow(|s| s.block_with_check(&xml, &id, check != 0))
    });
    leave(made.map(|(aim, report)| (aim.into_bytes(), report.json())))
}

#[cfg(test)]
mod tests {
    #[test]
    fn malformed_utf8_is_refused_without_replacement() {
        let at = super::room(1);
        // SAFETY: room returned one byte, used by export exactly once.
        let status = unsafe {
            at.write(0xff);
            super::export_docx(at, 1)
        };
        assert_eq!(status, 1);
        super::RESULTS.with_borrow(|r| assert!(r[0].starts_with(b"AIM_UTF8:")));
    }
}
