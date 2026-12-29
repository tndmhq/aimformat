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
mod oracle;
mod package;
mod source;
mod table;
#[rustfmt::skip] // made by tools/gen_tables.py
mod tables;
mod word;
mod xml;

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
        Self(format!("XML_PARSE: {e}"))
    }
}

pub(crate) type Result<T> = std::result::Result<T, Error>;

pub(crate) fn fail<T>(why: impl Into<String>) -> Result<T> {
    Err(Error(why.into()))
}

#[cfg(test)]
mod whole_file_tests {
    #![allow(clippy::unwrap_used)]

    use super::*;
    use crate::package::{Package, pack};
    use std::collections::BTreeMap;

    const NS: &str = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
    const ROOT: &str = r#"<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>"#;
    const RELS: &str = r#"<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>"#;

    fn word(body: &str, stylesheet: &str) -> Vec<u8> {
        let xml = format!(r#"<w:document xmlns:w="{NS}"><w:body>{body}</w:body></w:document>"#);
        let styles = format!(r#"<w:styles xmlns:w="{NS}">{stylesheet}</w:styles>"#);
        pack(&[
            ("_rels/.rels", ROOT),
            ("word/_rels/document.xml.rels", RELS),
            ("word/document.xml", &xml),
            ("word/styles.xml", &styles),
            ("word/custom.xml", "<kept/>"),
        ])
        .unwrap()
    }

    fn parts(zip: &[u8]) -> BTreeMap<String, Vec<u8>> {
        let p = Package::open(zip).unwrap();
        p.parts().iter().map(|part| (part.name.clone(), p.unpack(part).unwrap())).collect()
    }

    #[test]
    fn title_text_after_an_unsupported_child_is_carried() {
        let (output, left) = export("<html><head><title>A<b>B</b>C</title><style id=\"styles\">p{font-size:10pt}</style></head><body><main><p>x</p></main></body></html>").unwrap();
        let output = parts(&output);
        let core = std::str::from_utf8(&output["docProps/core.xml"]).unwrap();
        assert!(core.contains("<dc:title>AC</dc:title>"));
        assert!(left.contains("<b>"));
    }

    #[test]
    fn defaults_round_trip_without_a_normal_style() {
        let body = "<w:p><w:r><w:t>text</w:t></w:r></w:p>";
        let defaults = r#"<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/><w:sz w:val="22"/></w:rPr></w:rPrDefault></w:docDefaults>"#;
        let (aim, _) = import(&word(body, defaults)).unwrap();
        assert!(aim.contains("p{font-family:Calibri;font-size:11pt}"), "{aim}");
    }

    #[test]
    fn table_style_run_properties_survive_the_fresh_export() {
        let body = r#"<w:tbl><w:tblPr><w:tblStyle w:val="T"/></w:tblPr><w:tblGrid><w:gridCol w:w="600"/></w:tblGrid><w:tr><w:tc><w:p><w:r><w:t>text</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"#;
        let style = r#"<w:style w:type="table" w:styleId="T"><w:name w:val="Table Text"/><w:rPr><w:b/><w:color w:val="FF0000"/></w:rPr></w:style>"#;
        let (aim, _) = import(&word(body, style)).unwrap();
        assert!(aim.contains("font-weight:bold;color:#ff0000"), "{aim}");
    }

    #[test]
    fn kept_parts_and_neighbour_blocks_survive_text_edit() {
        let body = r#"<w:p w:rsidR="F00D"><w:r><w:t>hello world</w:t></w:r></w:p><!--between--><w:p><w:r><w:t>world</w:t></w:r></w:p>"#;
        let original = word(body, "");
        let (aim, _) = import(&original).unwrap();
        assert!(aim.contains("application/aim-source"));
        let before = parts(&original);
        assert_eq!(parts(&export(&aim).unwrap().0), before);
        let edited = parts(&export(&aim.replacen("hello world", "hello Earth", 1)).unwrap().0);
        let mut expected = before;
        expected.insert(
            "word/document.xml".into(),
            format!(
                r#"<w:document xmlns:w="{NS}"><w:body>{}</w:body></w:document>"#,
                body.replacen("hello world", "hello Earth", 1)
            )
            .into_bytes(),
        );
        assert_eq!(edited, expected);
    }

    #[test]
    fn text_edit_keeps_breaks_in_the_same_paragraph() {
        let body = "<w:p><w:r><w:t>first</w:t><w:br/><w:t>second</w:t></w:r></w:p>";
        let original = word(body, "");
        let (aim, _) = import(&original).unwrap();
        let edited = export(&aim.replacen("second", "changed", 1)).unwrap().0;
        assert_eq!(parts(&edited), parts(&word(&body.replace("second", "changed"), "")));
    }

    #[test]
    fn insertion_into_a_drawing_paragraph_keeps_all_original_markup() {
        let body =
            r#"<w:p w:rsidR="A"><w:r><w:drawing><w:t>unrepresented</w:t></w:drawing></w:r></w:p>"#;
        let original = word(body, "");
        let (aim, _) = import(&original).unwrap();
        let edit = aim.replacen("></p>", ">added</p>", 1);
        assert_ne!(aim, edit);
        let output = parts(&export(&edit).unwrap().0);
        let xml = std::str::from_utf8(&output["word/document.xml"]).unwrap();
        assert!(xml.contains(&body[..body.len() - 6]), "{xml}");
        assert!(xml.contains(">added</w:t>"));
    }

    #[test]
    fn empty_paragraph_insertion_preserves_strict_namespace() {
        let original = word("<w:p/>", "");
        let strict = "http://purl.oclc.org/ooxml/wordprocessingml/main";
        let mut writer = crate::package::Writer::default();
        for (name, bytes) in parts(&original) {
            let text = String::from_utf8(bytes).unwrap().replace(NS, strict);
            writer.add(&name, text.as_bytes()).unwrap();
        }
        let (aim, _) = import(&writer.finish()).unwrap();
        let edit = aim.replacen("></p>", ">added</p>", 1);
        assert_ne!(aim, edit);
        let output = parts(&export(&edit).unwrap().0);
        let xml = std::str::from_utf8(&output["word/document.xml"]).unwrap();
        let doc = roxmltree::Document::parse(xml).unwrap();
        let run = doc.descendants().find(|n| n.tag_name().name() == "r").unwrap();
        assert_eq!(run.tag_name().namespace(), Some(strict));
    }

    #[test]
    fn source_patch_accepts_run_and_cell_look_edits() {
        let p = "<w:p><w:r><w:t>text</w:t></w:r></w:p>";
        let original = word(p, "");
        let (aim, _) = import(&original).unwrap();
        let bold = aim.replacen(">text</p>", "><b>text</b></p>", 1);
        assert_ne!(aim, bold);
        let edited = export(&bold).unwrap().0;
        assert!(
            String::from_utf8(parts(&edited)["word/document.xml"].clone())
                .unwrap()
                .contains("<w:b/>")
        );
        let table = format!(
            "<w:tbl><w:tblGrid><w:gridCol w:w=\"400\"/></w:tblGrid><w:tr><w:tc>{p}</w:tc></w:tr></w:tbl>"
        );
        let (aim, _) = import(&word(&table, "")).unwrap();
        let edit = aim.replacen("<td>", "<td style=\"width:30pt\">", 1);
        let extra_row = aim.replacen("</table>", "<tr><td>new row</td></tr></table>", 1);
        let expanded = export(&extra_row).unwrap().0;
        let expanded_parts = parts(&expanded);
        let xml = String::from_utf8(expanded_parts["word/document.xml"].clone()).unwrap();
        assert_eq!(xml.matches("<w:tr>").count(), 2);
        let edited = export(&edit).unwrap().0;
        assert!(
            String::from_utf8(parts(&edited)["word/document.xml"].clone())
                .unwrap()
                .contains("w:w=\"600\"")
        );
    }

    #[test]
    fn regeneration_cannot_discard_xml_comments_or_processing_instructions() {
        for markup in ["<!--keep-->", "<?keep data?>"] {
            let original = word(&format!("<w:p>{markup}<w:r><w:t>text</w:t></w:r></w:p>"), "");
            let (aim, _) = import(&original).unwrap();
            let edit = aim.replacen(">text</p>", "><b>text</b></p>", 1);
            let error = export(&edit).unwrap_err();
            assert!(error.0.starts_with("SOURCE_UNREPRESENTED:"), "{error}");
            let text_edit = aim.replacen(">text</p>", ">changed</p>", 1);
            let output = parts(&export(&text_edit).unwrap().0);
            let xml = std::str::from_utf8(&output["word/document.xml"]).unwrap();
            assert!(xml.contains(markup));
        }
    }

    #[test]
    fn source_patch_uses_the_imported_style_naming_order() {
        let styles = r#"<w:style w:type="paragraph" w:styleId="Unused"><w:name w:val="Duplicate"/><w:rPr><w:b/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="Used"><w:name w:val="Duplicate"/><w:rPr><w:i/></w:rPr></w:style>"#;
        let body =
            r#"<w:p><w:pPr><w:pStyle w:val="Used"/></w:pPr><w:r><w:t>text</w:t></w:r></w:p>"#;
        let original = word(body, styles);
        let (aim, _) = import(&original).unwrap();
        let edit =
            aim.replacen("class=\"duplicate\"", "class=\"duplicate\" style=\"font-size:14pt\"", 1);
        assert_ne!(aim, edit);
        let output = parts(&export(&edit).unwrap().0);
        let xml = std::str::from_utf8(&output["word/document.xml"]).unwrap();
        assert!(xml.contains("<w:pStyle w:val=\"Used\"/>"), "{xml}");
        assert!(xml.contains("<w:sz w:val=\"28\"/>"), "{xml}");
    }

    #[test]
    fn oracle_evaluates_conditional_table_run_properties() {
        let body = "<w:tbl><w:tblPr><w:tblStyle w:val=\"T\"/><w:tblLook w:firstRow=\"1\"/></w:tblPr><w:tblGrid><w:gridCol w:w=\"400\"/></w:tblGrid><w:tr><w:tc><w:p><w:r><w:t>text</w:t></w:r></w:p></w:tc></w:tr></w:tbl>";
        let style = "<w:style w:type=\"table\" w:styleId=\"T\"><w:tblStylePr w:type=\"firstRow\"><w:rPr><w:b/></w:rPr></w:tblStylePr></w:style>";
        let original = word(body, style);
        let changed = word(body, &style.replace("<w:b/>", ""));
        assert!(
            oracle::check(&Package::open(&original).unwrap(), &changed, &Report::default())
                .is_err()
        );
    }

    #[test]
    fn italic_style_and_cancelling_chain_round_trip() {
        let styles = "<w:style w:type=\"character\" w:styleId=\"A\"><w:name w:val=\"Emphasis A\"/><w:rPr><w:i/></w:rPr></w:style><w:style w:type=\"character\" w:styleId=\"B\"><w:name w:val=\"Emphasis B\"/><w:basedOn w:val=\"A\"/><w:rPr><w:i/></w:rPr></w:style>";
        for id in ["A", "B"] {
            let body = format!(
                "<w:p><w:r><w:rPr><w:rStyle w:val=\"{id}\"/></w:rPr><w:t>text</w:t></w:r></w:p>"
            );
            import(&word(&body, styles)).unwrap();
        }
    }

    #[test]
    fn oracle_checks_vertical_merge_occupancy() {
        let a = r#"<w:tr><w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr><w:p/></w:tc></w:tr>"#;
        let b = "<w:tr><w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p/></w:tc></w:tr>";
        let first = word(&format!("<w:tbl>{a}{b}{b}</w:tbl>"), "");
        let second = word(&format!("<w:tbl>{a}{b}</w:tbl>"), "");
        assert!(
            oracle::check(&Package::open(&first).unwrap(), &second, &Report::default()).is_err()
        );
    }

    #[test]
    fn a_listed_property_does_not_excuse_loss_elsewhere() {
        let original = word("<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>x</w:t></w:r></w:p>", "");
        let changed = word("<w:p><w:r><w:t>x</w:t></w:r></w:p>", "");
        let mut report = Report::default();
        report.list("w:rPr/w:b".into(), 1);
        assert!(oracle::check(&Package::open(&original).unwrap(), &changed, &report).is_err());
    }

    /// Optional offline measurement; the caller supplies public specimens.
    #[test]
    #[ignore = "requires AIM_WORD_MEASURE with input files"]
    fn measure_largest_files() {
        let files = std::env::var_os("AIM_WORD_MEASURE").unwrap();
        for path in std::env::split_paths(&files) {
            let data = std::fs::read(&path).unwrap();
            let start = std::time::Instant::now();
            let result = import(&data);
            let import_ms = start.elapsed().as_secs_f64() * 1000.0;
            let (aim, report) = match result {
                Ok(result) => result,
                Err(error) => {
                    println!("{} refused: {}", path.file_name().unwrap().to_string_lossy(), error);
                    continue;
                }
            };
            let start = std::time::Instant::now();
            export(&aim).unwrap();
            let export_ms = start.elapsed().as_secs_f64() * 1000.0;
            let start_source = aim.find("<script type=\"application/aim-source\"").unwrap();
            let end_source = start_source
                + aim[start_source..].find("</script>\n").unwrap()
                + "</script>\n".len();
            let fresh_aim = format!("{}{}", &aim[..start_source], &aim[end_source..]);
            let fresh = export(&fresh_aim).unwrap().0;
            let package = Package::open(&data).unwrap();
            let start = std::time::Instant::now();
            oracle::check(&package, &fresh, &report).unwrap();
            let check_ms = start.elapsed().as_secs_f64() * 1000.0;
            println!(
                "{} bytes={} import_ms={import_ms:.3} export_ms={export_ms:.3} self_check_ms={check_ms:.3}",
                path.file_name().unwrap().to_string_lossy(),
                data.len()
            );
        }
    }

    #[test]
    fn generated_output_mutations_are_detected() {
        let sheet = r#"<w:docDefaults><w:rPrDefault><w:rPr><w:sz w:val="24"/><w:rFonts w:ascii="Courier" w:hAnsi="Courier"/></w:rPr></w:rPrDefault></w:docDefaults>"#;
        let p = r#"<w:p><w:r><w:rPr><w:b/><w:i/><w:u w:val="single"/><w:color w:val="112233"/></w:rPr><w:t>letter</w:t></w:r></w:p>"#;
        let body = format!("{p}{p}{p}{p}{p}{p}{p}{p}");
        let before = word(&body, sheet);
        let before = Package::open(&before).unwrap();
        let mut detected = 0;
        for (old, new) in [
            ("<w:b/>", ""),
            ("<w:i/>", ""),
            (r#"<w:u w:val="single"/>"#, ""),
            ("112233", "332211"),
            ("letter", "changed"),
        ] {
            let hits: Vec<_> = body.match_indices(old).map(|(i, _)| i).collect();
            assert_eq!(hits.len(), 8);
            for at in hits {
                let mut mutated = body.clone();
                mutated.replace_range(at..at + old.len(), new);
                let result = oracle::check(&before, &word(&mutated, sheet), &Report::default());
                assert!(result.is_err(), "missed {old:?} at {at}");
                detected += 1;
            }
        }
        assert_eq!(detected, 40);
        println!("{detected}/40 generated Word mutations detected");
    }
}
