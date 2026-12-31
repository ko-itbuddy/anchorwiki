use pyo3::prelude::*;

mod redaction;
mod shell_ast;
mod sqldump6;
mod tokens;

#[pymodule]
fn gungye_wiki_rs(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<redaction::Scanner>()?;
    module.add_function(wrap_pyfunction!(shell_ast::bash_commands, module)?)?;
    module.add_function(wrap_pyfunction!(sqldump6::dump_lines, module)?)?;
    module.add_function(wrap_pyfunction!(sqldump6::plain_values, module)?)?;
    module.add_function(wrap_pyfunction!(sqldump6::sha256_text, module)?)?;
    module.add_function(wrap_pyfunction!(tokens::split_identifier, module)?)?;
    module.add_function(wrap_pyfunction!(tokens::normalize_nfc, module)?)?;
    module.add_function(wrap_pyfunction!(tokens::tokenize_text, module)?)?;
    Ok(())
}
