use serde::{Deserialize, Serialize};

#[derive(Debug, Deserialize, Serialize)]
pub struct Excerpt {
    pub source: String,
    pub text: String,
    pub old_text: Option<String>,
    pub current_text: Option<String>,
    pub changed: bool,
}

#[derive(Debug, Deserialize, Serialize)]
pub struct ReviewItem {
    pub row_key: String,
    pub row_sha256: String,
    pub next_round: u64,
    pub statement: String,
    pub evidence: Vec<Excerpt>,
    pub evidence_ok: bool,
}

impl ReviewItem {
    pub fn has_displayable_evidence(&self) -> bool {
        self.evidence_ok
            && !self.evidence.is_empty()
            && self
                .evidence
                .iter()
                .all(|piece| !piece.changed && !piece.text.trim().is_empty())
    }

    pub(crate) fn cjk_chars(&self) -> impl Iterator<Item = char> + '_ {
        let excerpts = self.evidence.iter().flat_map(|piece| {
            [
                Some(piece.source.as_str()),
                Some(piece.text.as_str()),
                piece.old_text.as_deref(),
                piece.current_text.as_deref(),
            ]
            .into_iter()
            .flatten()
            .flat_map(str::chars)
        });
        self.statement.chars().chain(excerpts).filter(|ch| {
            matches!(*ch,
                '\u{1100}'..='\u{11ff}' | '\u{2e80}'..='\u{33ff}' | '\u{3400}'..='\u{4dbf}' |
                '\u{4e00}'..='\u{9fff}' | '\u{a960}'..='\u{a97f}' | '\u{ac00}'..='\u{d7ff}' |
                '\u{f900}'..='\u{faff}' | '\u{fe30}'..='\u{fe4f}' | '\u{ff00}'..='\u{ffef}' |
                '\u{1aff0}'..='\u{1b2ff}' | '\u{20000}'..='\u{2ffff}' | '\u{30000}'..='\u{323af}'
            )
        })
    }
}

#[derive(Debug, PartialEq, Eq)]
pub enum ConfirmBlocked {
    MissingEvidence,
    MissingGlyphs,
    MissingReason,
    EndOfQueue,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "snake_case")]
enum Decision {
    Pass,
    Refuted,
}

#[derive(Debug, Serialize)]
pub struct Verdict {
    row_key: String,
    row_sha256: String,
    verdict: Decision,
    reason: String,
}

pub struct ReviewSession {
    items: Vec<ReviewItem>,
    readable: Vec<bool>,
    current: usize,
    verdicts: Vec<Verdict>,
}

impl ReviewSession {
    pub fn new(items: Vec<ReviewItem>, cjk_glyph_available: impl Fn(char) -> bool) -> Self {
        let readable = items
            .iter()
            .map(|item| item.cjk_chars().all(&cjk_glyph_available))
            .collect();
        Self {
            items,
            readable,
            current: 0,
            verdicts: Vec::new(),
        }
    }

    pub fn current(&self) -> Option<&ReviewItem> {
        self.items.get(self.current)
    }

    pub(crate) fn current_missing_glyphs(&self) -> bool {
        self.readable.get(self.current) == Some(&false)
    }

    pub(crate) fn can_confirm(&self, reason: &str) -> Result<(), ConfirmBlocked> {
        let item = self.current().ok_or(ConfirmBlocked::EndOfQueue)?;
        if !item.has_displayable_evidence() {
            return Err(ConfirmBlocked::MissingEvidence);
        }
        if self.current_missing_glyphs() {
            return Err(ConfirmBlocked::MissingGlyphs);
        }
        if reason.trim().is_empty() {
            return Err(ConfirmBlocked::MissingReason);
        }
        Ok(())
    }

    pub fn confirm_current(&mut self, reason: &str) -> Result<(), ConfirmBlocked> {
        self.can_confirm(reason)?;
        self.decide(Decision::Pass, reason)
    }

    pub fn refute_current(&mut self, reason: &str) -> Result<(), ConfirmBlocked> {
        self.decide(Decision::Refuted, reason)
    }

    fn decide(&mut self, verdict: Decision, reason: &str) -> Result<(), ConfirmBlocked> {
        let item = self.current().ok_or(ConfirmBlocked::EndOfQueue)?;
        let reason = reason.trim();
        if reason.is_empty() {
            return Err(ConfirmBlocked::MissingReason);
        }
        self.verdicts.push(Verdict {
            row_key: item.row_key.clone(),
            row_sha256: item.row_sha256.clone(),
            verdict,
            reason: reason.into(),
        });
        self.skip_current();
        Ok(())
    }

    pub fn skip_current(&mut self) {
        if self.current().is_some() {
            self.current += 1;
        }
    }

    pub fn decision_count(&self) -> usize {
        self.verdicts.len()
    }

    pub(crate) fn take_verdicts(&mut self) -> Vec<Verdict> {
        std::mem::take(&mut self.verdicts)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn item(evidence_ok: bool, text: &str, changed: bool) -> ReviewItem {
        ReviewItem {
            row_key: "node:example".into(),
            row_sha256: "digest".into(),
            next_round: 1,
            statement: "검토할 문장".into(),
            evidence: vec![Excerpt {
                source: "document".into(),
                text: text.into(),
                old_text: None,
                current_text: None,
                changed,
            }],
            evidence_ok,
        }
    }

    #[test]
    fn confirmation_checks_resolution_and_the_excerpt() {
        let mut missing = item(true, "근거", false);
        missing.evidence.clear();
        for item in [
            missing,
            item(false, "근거", false),
            item(true, " \n ", false),
            item(true, "변경된 근거", true),
        ] {
            let mut session = ReviewSession::new(vec![item], |_| true);
            assert_eq!(
                session.confirm_current("확인"),
                Err(ConfirmBlocked::MissingEvidence)
            );
            assert!(session.current().is_some());
            assert_eq!(session.decision_count(), 0);
        }
    }

    #[test]
    fn confirmation_requires_cjk_glyphs_only_for_items_that_use_them() {
        let hangul_statement = item(true, "excerpt", false);
        let mut hangul_excerpt = item(true, "근거", false);
        hangul_excerpt.statement = "Statement".into();
        let mut han_excerpt = item(true, "根據", false);
        han_excerpt.statement = "Statement".into();
        let mut ascii = item(true, "excerpt", false);
        ascii.statement = "Statement".into();
        let mut session = ReviewSession::new(
            vec![hangul_statement, hangul_excerpt, han_excerpt, ascii],
            |_| false,
        );
        for _ in 0..3 {
            assert_eq!(
                session.confirm_current("checked"),
                Err(ConfirmBlocked::MissingGlyphs)
            );
            assert_eq!(session.decision_count(), 0);
            session.skip_current();
        }
        session.confirm_current("checked").unwrap();

        let mut partial = ReviewSession::new(vec![item(true, "근거", false)], |ch| ch != '거');
        assert_eq!(
            partial.confirm_current("checked"),
            Err(ConfirmBlocked::MissingGlyphs)
        );
        let mut loaded = ReviewSession::new(vec![item(true, "근거", false)], |_| true);
        loaded.confirm_current("checked").unwrap();
    }

    #[test]
    fn records_only_decisions_and_serializes_the_bridge_contract() {
        let mut session = ReviewSession::new(
            vec![
                item(true, "근거", false),
                item(false, "", false),
                item(true, "근거", false),
            ],
            |_| true,
        );
        assert_eq!(
            session.confirm_current(" "),
            Err(ConfirmBlocked::MissingReason)
        );
        session.confirm_current(" 원문과 일치 ").unwrap();
        session.refute_current("사실과 다름").unwrap();
        session.skip_current();
        assert_eq!(
            session.confirm_current("확인"),
            Err(ConfirmBlocked::EndOfQueue)
        );
        assert_eq!(
            serde_json::to_value(session.take_verdicts()).unwrap(),
            json!([
                {"row_key":"node:example","row_sha256":"digest","verdict":"pass","reason":"원문과 일치"},
                {"row_key":"node:example","row_sha256":"digest","verdict":"refuted","reason":"사실과 다름"}
            ])
        );
    }
}
