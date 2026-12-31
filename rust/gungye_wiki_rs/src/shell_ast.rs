use pyo3::{exceptions::PyRuntimeError, prelude::*};
use tree_sitter::Parser;

type CommandParts<'a> = (Vec<&'a str>, Vec<&'a str>);

#[pyfunction]
pub(crate) fn bash_commands(text: &str) -> PyResult<Option<CommandParts<'_>>> {
    let mut parser = Parser::new();
    parser
        .set_language(&tree_sitter_bash::LANGUAGE.into())
        .map_err(|error| PyRuntimeError::new_err(error.to_string()))?;
    let Some(tree) = parser.parse(text, None) else {
        return Ok(None);
    };
    let root = tree.root_node();
    if root.has_error() {
        return Ok(None);
    }
    let (mut commands, mut redirects) = (Vec::new(), Vec::new());
    let mut cursor = root.walk();
    loop {
        let node = cursor.node();
        match node.kind() {
            "command" => commands.push(&text[node.byte_range()]),
            "file_redirect" => redirects.push(&text[node.byte_range()]),
            _ => (),
        }
        if cursor.goto_first_child() {
            continue;
        }
        while !cursor.goto_next_sibling() {
            if !cursor.goto_parent() {
                return Ok(Some((commands, redirects)));
            }
        }
    }
}
