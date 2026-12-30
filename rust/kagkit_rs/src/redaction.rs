use pyo3::{exceptions::PyValueError, prelude::*};
use regex::Regex;

#[pyclass(frozen)]
pub(crate) struct Scanner(Regex);

#[pymethods]
impl Scanner {
    #[new]
    fn new(pattern: &str) -> PyResult<Self> {
        Regex::new(pattern)
            .map(Self)
            .map_err(|error| PyValueError::new_err(error.to_string()))
    }

    fn spans(&self, text: &str) -> Vec<(usize, usize)> {
        let mut previous_end = 0;
        let mut position = 0;
        self.0
            .find_iter(text)
            .map(|found| {
                let start = position + text[previous_end..found.start()].chars().count();
                position = start + found.as_str().chars().count();
                previous_end = found.end();
                (start, position)
            })
            .collect()
    }

    fn has_match(&self, text: &str) -> bool {
        self.0.is_match(text)
    }
}
