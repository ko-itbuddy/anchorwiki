use memchr::memchr_iter;
use pyo3::prelude::*;
use serde_json::Value;
use sha2::{Digest, Sha256};
use sqlparser::{
    dialect::SQLiteDialect,
    tokenizer::{Token, Tokenizer, Whitespace},
};

#[pyfunction]
pub(crate) fn dump_lines(text: &str) -> Vec<&str> {
    let mut start = 0;
    let mut lines = Vec::new();
    for end in memchr_iter(b'\n', text.as_bytes()) {
        lines.push(&text[start..end]);
        start = end + 1;
    }
    if start < text.len() {
        lines.push(&text[start..]);
    }
    lines
}

#[pyfunction]
pub(crate) fn sha256_text(text: &str) -> String {
    format!("{:x}", Sha256::digest(text.as_bytes()))
}

#[pyfunction]
pub(crate) fn plain_values(text: &str) -> Option<String> {
    let tokens = Tokenizer::new(&SQLiteDialect {}, text).tokenize().ok()?;
    let mut values = Vec::new();
    let mut expecting_value = true;
    for token in tokens {
        if matches!(token, Token::Whitespace(Whitespace::Space | Whitespace::Tab)) {
            continue;
        }
        if !expecting_value {
            if token != Token::Comma {
                return None;
            }
            expecting_value = true;
            continue;
        }
        values.push(match token {
            Token::SingleQuotedString(string) => Value::String(string),
            Token::Word(word) if word.quote_style.is_none() => match word.value.as_str() {
                "TRUE" => Value::Bool(true),
                "FALSE" => Value::Bool(false),
                "NULL" => Value::Null,
                _ => return None,
            },
            Token::Number(number, false)
                if number.len() <= 19 && number.bytes().all(|b| b.is_ascii_digit()) =>
            {
                Value::from(number.parse::<i64>().ok()?)
            }
            _ => return None,
        });
        expecting_value = false;
    }
    serde_json::to_string(&values).ok()
}
