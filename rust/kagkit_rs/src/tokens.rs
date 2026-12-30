use pyo3::prelude::*;
use regex::Regex;
use std::sync::LazyLock;
use unicode_normalization::UnicodeNormalization;
use unicode_segmentation::UnicodeSegmentation;

#[pyfunction]
pub(crate) fn normalize_nfc(text: &str) -> String {
    text.nfc().collect()
}

#[pyfunction]
pub(crate) fn split_identifier(text: &str) -> Vec<&str> {
    // The caller sends ASCII, for which each grapheme is one byte except CRLF.
    let mut pieces = Vec::new();
    for field in text.split(|ch: char| ch.is_ascii_whitespace() || matches!(ch, '_' | '-' | '.' | '/' | ':')) {
        let mut start = 0;
        let bytes = field.as_bytes();
        for (at, grapheme) in field.grapheme_indices(true).skip(1) {
            let before = bytes[at - 1];
            if grapheme.as_bytes()[0].is_ascii_uppercase()
                && (before.is_ascii_lowercase()
                    || before.is_ascii_digit()
                    || before.is_ascii_uppercase() && bytes.get(at + 1).is_some_and(u8::is_ascii_lowercase))
            {
                pieces.push(&field[start..at]);
                start = at;
            }
        }
        if start < field.len() {
            pieces.push(&field[start..]);
        }
    }
    pieces
}

static WORD: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"[A-Za-z0-9가-힣_]+").expect("valid word pattern"));

#[pyfunction]
pub(crate) fn tokenize_text(text: &str) -> Vec<String> {
    let mut tokens = Vec::new();
    for found in WORD.find_iter(text) {
        // ASCII and precomposed Hangul syllables are closed under NFC.
        let word = found.as_str();
        let lower = normalize_nfc(word).to_ascii_lowercase();
        tokens.push(lower.clone());
        for part in split_identifier(word) {
            if part.chars().count() >= 2 {
                let piece = part.to_ascii_lowercase();
                if piece != lower {
                    tokens.push(piece);
                }
            }
        }
    }
    tokens
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unicode_words_and_identifier_parts() {
        assert_eq!(normalize_nfc("A\u{030a}"), "Å");
        assert_eq!(
            tokenize_text("HTTPClient 한글_withName a"),
            ["httpclient", "http", "client", "한글_withname", "한글", "with", "name", "a"]
        );
    }
}
