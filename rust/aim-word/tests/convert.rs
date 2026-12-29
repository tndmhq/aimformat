//! Blocks and damaged files. What whole files give is checked from Python (test_module.py).
#![allow(clippy::unwrap_used)]
use aim_word::{Sheet, Styles, import};

const STYLES: &str = r#"<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/><w:sz w:val="22"/></w:rPr></w:rPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="H"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:rPr><w:b/></w:rPr></w:style>
<w:style w:type="character" w:styleId="S"><w:name w:val="Strong"/><w:rPr><w:b/></w:rPr></w:style>
</w:styles>"#;
/// The same styles in `.aim`.
const SHEET: &str = "p{font-family:Calibri;font-size:11pt}\nh1{font-family:Calibri;font-size:11pt;font-weight:bold}\n.strong{--on:text;font-weight:bold}\n";

fn aim(xml: &str) -> (String, String) {
    let (aim, report) = Styles::new(STYLES, None).unwrap().block(xml, "k2ma").unwrap();
    assert!(report.balances());
    (aim, report.json())
}

fn word(aim: &str) -> String {
    let (xml, left) = Sheet::new(SHEET).unwrap().block(aim).unwrap();
    assert!(left.is_empty(), "{left:?}");
    xml
}

fn run(looks: &str, text: &str) -> String {
    format!("<w:r><w:rPr>{looks}</w:rPr><w:t xml:space=\"preserve\">{text}</w:t></w:r>")
}

/// There and back again, and what `.aim` it is on the way.
fn both_ways(xml: &str, expected: &str) {
    let first = aim(xml).0;
    assert_eq!(first, expected);
    assert_eq!(aim(&word(&first)).0, expected, "after the way back");
}

#[test]
fn marks_nest_in_one_way() {
    let runs = [
        run("<w:i/>", "all "),
        run("<w:i/><w:b/>", "forty-two"),
        run("<w:i/>", " windows"),
        run("", " &amp; "),
        run("<w:b/><w:u w:val=\"single\"/>", "one"),
        run("<w:b/>", " door"),
    ];
    both_ways(
        &format!("<w:p>{}</w:p>", runs.concat()),
        r#"<p id="k2ma"><i>all <b>forty-two</b> windows</i> &amp; <b><u>one</u> door</b></p>"#,
    );
}

#[test]
fn looks_that_are_no_mark() {
    both_ways(
        &format!(
            "<w:p>{}</w:p>",
            run(
                "<w:rFonts w:ascii=\"Courier New\" w:hAnsi=\"Courier New\"/><w:sz w:val=\"21\"/><w:color w:val=\"C00000\"/><w:u w:val=\"wave\" w:color=\"00FF00\"/>",
                "x"
            )
        ),
        r#"<p id="k2ma"><span style='font-family:"Courier New";font-size:10.5pt;--underline:wave #00ff00;color:#c00000'>x</span></p>"#,
    );
}

/// Word turns bold round where a paragraph style and a character style both set it.
#[test]
fn bold_in_a_bold_style() {
    let runs = [run("", "a"), run("<w:rStyle w:val=\"S\"/>", "b"), run("<w:b w:val=\"0\"/>", "c")];
    let xml = format!("<w:p><w:pPr><w:pStyle w:val=\"H\"/></w:pPr>{}</w:p>", runs.concat());
    let expected = r#"<h1 id="k2ma">a<span class="strong" style="font-weight:normal">b</span><span style="font-weight:normal">c</span></h1>"#;
    assert_eq!(aim(&xml).0, expected);
    let back = word(expected);
    assert!(back.contains(r#"<w:rPr><w:rStyle w:val="strong"/></w:rPr><w:t>b"#), "{back}");
    assert!(back.contains(r#"<w:rPr><w:b w:val="0"/></w:rPr><w:t>c"#), "{back}");
}

#[test]
fn characters_that_are_elements_in_word() {
    both_ways(
        "<w:p><w:r><w:t>a</w:t><w:tab/><w:noBreakHyphen/><w:softHyphen/><w:br/><w:br w:type=\"page\"/><w:t>\u{a0}\u{200b}</w:t></w:r></w:p>",
        "<p id=\"k2ma\">a\t\u{2011}&shy;<br><br class=\"page\">&nbsp;&#x200b;</p>",
    );
}

#[test]
fn cells_merge_and_rows_leave_columns_out() {
    let cell = |more: &str, text: &str| {
        let run = if text.is_empty() { String::new() } else { run("", text) };
        format!("<w:tc><w:tcPr>{more}</w:tcPr><w:p>{run}</w:p></w:tc>")
    };
    let line = r#"<w:bottom w:val="single" w:sz="12" w:space="0" w:color="auto"/>"#;
    let rows = [
        cell(
            r#"<w:vMerge w:val="restart"/><w:shd w:val="clear" w:color="auto" w:fill="D9E2F3"/>"#,
            "A",
        ),
        cell(&format!(r#"<w:gridSpan w:val="2"/><w:tcBorders>{line}</w:tcBorders>"#), "B"),
        "</w:tr><w:tr>".into(),
        cell("<w:vMerge/>", ""),
        cell("", "C"),
        cell("", "D"),
        "</w:tr><w:tr><w:trPr><w:gridBefore w:val=\"1\"/><w:gridAfter w:val=\"1\"/></w:trPr>"
            .into(),
        cell("", "E"),
    ];
    let grid = "<w:tblGrid><w:gridCol w:w=\"1000\"/><w:gridCol w:w=\"999\"/><w:gridCol w:w=\"1\"/></w:tblGrid>";
    both_ways(
        &format!("<w:tbl>{grid}<w:tr>{}</w:tr></w:tbl>", rows.concat()),
        "<table id=\"k2ma\"><colgroup><col style=\"width:50pt\"><col style=\"width:49.95pt\"><col style=\"width:.05pt\"></colgroup>\n\
         <tr><td style=\"background:#d9e2f3\" rowspan=\"2\">A</td><td style=\"border-bottom:1.5pt solid\" colspan=\"2\">B</td></tr>\n\
         <tr><td>C</td><td>D</td></tr>\n\
         <tr style=\"--before:1;--after:1\"><td>E</td></tr>\n</table>",
    );
}

#[test]
fn a_table_in_a_cell() {
    let inner = "<w:tbl><w:tblGrid><w:gridCol w:w=\"200\"/></w:tblGrid><w:tr><w:tc><w:p/></w:tc></w:tr></w:tbl>";
    both_ways(
        &format!(
            "<w:tbl><w:tblGrid><w:gridCol w:w=\"400\"/></w:tblGrid><w:tr><w:tc><w:p/><w:p/></w:tc></w:tr><w:tr><w:tc>{inner}<w:p/></w:tc></w:tr></w:tbl>"
        ),
        "<table id=\"k2ma\"><colgroup><col style=\"width:20pt\"></colgroup>\n<tr><td><p></p><p></p></td></tr>\n<tr><td><table><colgroup><col style=\"width:10pt\"></colgroup><tr><td></td></tr></table></td></tr>\n</table>",
    );
}

#[test]
fn what_is_not_known_is_listed() {
    let (text, ledger) = aim(
        "<w:p w:rsidR=\"00AA\"><w:pPr><w:jc w:val=\"center\"/></w:pPr><w:r><w:rPr><w:caps/></w:rPr><w:t>a</w:t><w:drawing><w:t>lost</w:t></w:drawing></w:r><w:ins><w:r><w:t>new</w:t></w:r></w:ins><w:del><w:r><w:delText>old</w:delText></w:r></w:del></w:p>",
    );
    assert_eq!(text, "<p id=\"k2ma\">aold</p>"); // the state before the change
    for named in [
        "w:p@rsidR",
        "w:p/w:pPr",
        "w:rPr/w:caps",
        "w:r/w:drawing",
        "w:p/w:ins",
        "w:del (what is inside is read)",
    ] {
        assert!(ledger.contains(&format!("\"{named}\"")), "{named} in {ledger}");
    }
    assert!(ledger.contains("\"lost_text\":7"), "{ledger}");
    let (_, left) = Sheet::new("")
        .unwrap()
        .block("<p id=\"a\" style=\"text-align:center\"><s>x</s></p>")
        .unwrap();
    assert_eq!(left.keys().collect::<Vec<_>>(), ["<p> text-align", "<s>"]);
    // a strike does not end the underline of a style, and both together keep it
    let sheet = Sheet::new(".a{text-decoration:underline}").unwrap();
    let (xml, _) = sheet
        .block("<p id=\"a\" class=\"a\"><span style=\"text-decoration:line-through\">x</span></p>")
        .unwrap();
    assert!(!xml.contains("<w:u "), "{xml}");
    let (xml, _) = sheet
        .block("<p id=\"a\"><span style=\"text-decoration:underline line-through\">x</span></p>")
        .unwrap();
    assert!(xml.contains("<w:u w:val=\"single\"/>"), "{xml}");
}

#[test]
fn damaged_files_are_refused() {
    let refused = |bytes: &[u8]| import(bytes).err().unwrap().0;
    assert_eq!(refused(b""), "ZIP_DIRECTORY: not a ZIP package, or a damaged one");
    assert_eq!(
        refused(b"PK\x05\x06\0\0\0\0\xff\xff\xff\xff\0\0\0\0\0\0\0\0\0\0"),
        "ZIP_DIRECTORY: not a ZIP package, or a damaged one"
    );
    assert!(refused(b"\xd0\xcf\x11\xe0 and more").contains(".doc"));
    let deep =
        |n: usize| "<w:tbl><w:tr><w:tc>".repeat(n) + "<w:p/>" + &"</w:tc></w:tr></w:tbl>".repeat(n);
    let styles = Styles::new(STYLES, None).unwrap();
    assert!(styles.block_with_check(&deep(50), "k2ma", false).is_ok());
    assert_eq!(
        styles.block(&deep(100_000), "k2ma").err().unwrap().0,
        "XML_DEPTH: elements nested too deeply"
    );
    let sheet = Sheet::new("").unwrap();
    for wrong in ["<p", "<p>", "</p>", "<p id=a>", "a & b", "<!-- a -->", "&#0;"] {
        assert!(sheet.block(wrong).is_err(), "{wrong}");
    }
    assert!(sheet.block(&"<b>".repeat(100_000)).is_err());
    assert!(Sheet::new("p{color:#000000").is_err());
}

#[test]
fn unsafe_style_references_are_refused_or_listed() {
    let sheet =
        r#".injected{--based-on:Normal"/><w:rPr><w:vanish/></w:rPr><w:basedOn w:val="Normal}"#;
    if let Ok(sheet) = Sheet::new(sheet) {
        let (_, left) = sheet.block("<p class=\"injected\">x</p>").unwrap();
        assert!(!left.is_empty());
    }
}

#[test]
fn unsupported_selector_is_refused_or_listed() {
    if let Ok(sheet) = Sheet::new("é{color:#000000}") {
        let (_, left) = sheet.block("<p>x</p>").unwrap();
        assert!(!left.is_empty());
    }
}

#[test]
fn inherited_style_toggles_cancel() {
    let sheet = STYLES.replace(
        "</w:styles>",
        r#"<w:style w:type="character" w:styleId="B"><w:name w:val="B"/><w:basedOn w:val="S"/><w:rPr><w:b/></w:rPr></w:style></w:styles>"#,
    );
    let (text, _) = Styles::new(&sheet, None)
        .unwrap()
        .block(r#"<w:p><w:r><w:rPr><w:rStyle w:val="B"/></w:rPr><w:t>x</w:t></w:r></w:p>"#, "k2ma")
        .unwrap();
    assert!(!text.contains("<b>"), "{text}");
}

#[test]
fn unsupported_text_is_refused_or_listed() {
    let result = Styles::new(STYLES, None)
        .unwrap()
        .block("<w:p><w:r><w:t>A&#x85;B</w:t></w:r></w:p>", "k2ma");
    if let Ok((_, report)) = result {
        assert_eq!(report.lost_text, 1);
        assert!(report.json().contains("U+0085"));
    }
}

#[test]
fn export_lists_head_and_paragraph_data() {
    let (_, left) = aim_word::export(
        r#"<html><head><title>T</title><meta name="author" content="Ada"></head><body><main><p lang="fr">bonjour</p></main></body></html>"#,
    )
    .unwrap();
    assert!(left.contains("author"), "{left}");
    assert!(left.contains("lang"), "{left}");
}

#[test]
fn block_reports_stylesheet_losses() {
    let (_, left) = Sheet::new("p{text-align:center}").unwrap().block("<p>x</p>").unwrap();
    assert!(left.contains_key("rule text-align"), "{left:?}");
}

#[test]
fn cell_look_width_beats_grid_width() {
    let (xml, _) = Sheet::new(".wide{--look:1;width:20pt}")
        .unwrap()
        .block(r#"<table><colgroup><col style="width:10pt"></colgroup><tr><td class="wide">x</td></tr></table>"#)
        .unwrap();
    assert!(xml.contains(r#"<w:tcW w:w="400" w:type="dxa"/>"#), "{xml}");
}

#[test]
fn every_attribute_has_its_own_outcome() {
    let unknown: String = (0..31).map(|i| format!(" w:a{i}=\"1\"")).collect();
    let (_, report) = aim(&format!(
        "<w:p><w:r><w:rPr><w:sz{unknown} w:val=\"22\"/></w:rPr><w:t>x</w:t></w:r></w:p>"
    ));
    for i in 0..31 {
        assert!(report.contains(&format!("\"w:sz@a{i}\"")), "{report}");
    }
}

#[test]
fn export_refuses_unplaced_text_and_extra_roots() {
    for input in [
        "<html><head></head><body><main>lost<p>x</p></main></body></html>",
        "<html><head></head><body><main><p>x</p></main></body></html><p>lost</p>",
        "<!discard me><html><head></head><body><main><p>x</p></main></body></html>",
    ] {
        assert!(aim_word::export(input).is_err(), "{input}");
    }
}

#[test]
fn text_beside_cell_blocks_is_listed() {
    let (_, left) = Sheet::new("")
        .unwrap()
        .block("<table><colgroup><col></colgroup><tr><td>lost<p>kept</p></td></tr></table>")
        .unwrap();
    assert_eq!(left.get("text in <td>"), Some(&4));
}

#[test]
fn foreign_border_elements_stay_listed() {
    let (_, report) = Styles::new(STYLES, None).unwrap().block(
        "<w:tbl xmlns:x=\"urn:foreign\"><w:tblPr><w:tblBorders><x:top x:val=\"single\"/></w:tblBorders></w:tblPr><w:tblGrid><w:gridCol w:w=\"400\"/></w:tblGrid><w:tr><w:tc><w:p/></w:tc></w:tr></w:tbl>", "k2ma"
    ).unwrap();
    assert!(report.json().contains("x:top"));
}

#[test]
fn properties_on_the_wrong_target_are_listed() {
    let sheet = Sheet::new(".wide{--look:1;width:20pt}").unwrap();
    for block in ["<p class=\"wide\">x</p>", "<p><span class=\"wide\">x</span></p>"] {
        let (_, left) = sheet.block(block).unwrap();
        assert!(left.keys().any(|key| key.contains("width")));
    }
    let (_, left) = sheet.block("<table><colgroup><col></colgroup><tr><td style=\"font-weight:bold\"><p>x</p></td></tr></table>").unwrap();
    assert!(left.keys().any(|key| key.contains("font-weight")));
}

#[test]
fn invalid_enumerations_are_listed_and_do_not_override_valid_values() {
    let (xml, left) = Sheet::new("").unwrap().block("<table style=\"table-layout:fixed;table-layout:unknown\"><colgroup><col></colgroup><tr><td>x</td></tr></table>").unwrap();
    assert!(xml.contains("<w:tblLayout w:type=\"fixed\"/>"));
    assert!(left.keys().any(|key| key.contains("table-layout")));
    let (_, report) = Styles::new(STYLES, None)
        .unwrap()
        .block("<w:p><w:r><w:br w:type=\"unknown\"/></w:r></w:p>", "k2ma")
        .unwrap();
    assert!(report.json().contains("w:br@type"));
}
