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
    assert_eq!(refused(b""), "not a ZIP package, or a damaged one");
    assert_eq!(
        refused(b"PK\x05\x06\0\0\0\0\xff\xff\xff\xff\0\0\0\0\0\0\0\0\0\0"),
        "not a ZIP package, or a damaged one"
    );
    assert!(refused(b"\xd0\xcf\x11\xe0 and more").contains(".doc"));
    let deep =
        |n: usize| "<w:tbl><w:tr><w:tc>".repeat(n) + "<w:p/>" + &"</w:tc></w:tr></w:tbl>".repeat(n);
    let styles = Styles::new(STYLES, None).unwrap();
    assert!(styles.block(&deep(50), "k2ma").is_ok());
    assert_eq!(styles.block(&deep(100_000), "k2ma").err().unwrap().0, "elements nested too deeply");
    let sheet = Sheet::new("").unwrap();
    for wrong in ["<p", "<p>", "</p>", "<p id=a>", "a & b", "<!-- a -->", "&#0;"] {
        assert!(sheet.block(wrong).is_err(), "{wrong}");
    }
    assert!(sheet.block(&"<b>".repeat(100_000)).is_err());
    assert!(Sheet::new("p{color:#000000").is_err());
}
