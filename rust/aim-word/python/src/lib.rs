//! The converter for Python: one compiled module for all versions from 3.10.
use pyo3::{exceptions::PyValueError, prelude::*};

fn refused(e: aim_word::Error) -> PyErr {
    PyValueError::new_err(e.0)
}

/// The styles of a `.aim` document, ready to turn its blocks into Word XML.
#[pyclass(frozen)]
struct Sheet(aim_word::Sheet);

#[pymethods]
impl Sheet {
    #[new]
    fn new(styles: &str) -> PyResult<Self> {
        aim_word::Sheet::new(styles).map(Self).map_err(refused)
    }

    /// `(xml, listed)`: a block as Word XML, and as JSON what did not get into it.
    fn block(&self, source: &str) -> PyResult<(String, String)> {
        let (xml, left) = self.0.block(source).map_err(refused)?;
        Ok((xml, aim_word::listed(&left)))
    }
}

/// The styles of a Word file, ready to turn its blocks into `.aim`.
#[pyclass(frozen)]
struct Styles(aim_word::Styles);

#[pymethods]
impl Styles {
    #[new]
    #[pyo3(signature = (styles, theme=None))]
    fn new(styles: &str, theme: Option<&str>) -> PyResult<Self> {
        aim_word::Styles::new(styles, theme).map(Self).map_err(refused)
    }

    /// `(aim, ledger)`: a block of Word XML as a `.aim` block with this id.
    #[pyo3(signature = (xml, id, *, check=true))]
    fn block(&self, xml: &str, id: &str, check: bool) -> PyResult<(String, String)> {
        let (aim, report) = self.0.block_with_check(xml, id, check).map_err(refused)?;
        Ok((aim, report.json()))
    }
}

/// Word files to `.aim` documents and back.
#[pymodule]
mod aimformat_word {
    use super::*;

    #[pymodule_export]
    use super::{Sheet, Styles};

    /// `(aim, ledger)`: the document, and as JSON what became of everything in the file.
    #[pyfunction]
    fn import_docx(py: Python<'_>, data: &[u8]) -> PyResult<(String, String)> {
        let (aim, report) = py.detach(|| aim_word::import(data)).map_err(refused)?;
        Ok((aim, report.json()))
    }

    /// `(docx, listed)`: the Word file, and as JSON what did not get into it.
    #[pyfunction]
    fn export_docx(py: Python<'_>, source: &str) -> PyResult<(Vec<u8>, String)> {
        py.detach(|| aim_word::export(source)).map_err(refused)
    }
}
