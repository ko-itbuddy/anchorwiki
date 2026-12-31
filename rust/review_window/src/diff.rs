use similar::{DiffTag, TextDiff};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mark {
    Unchanged,
    Added,
    Removed,
    Changed,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Line<'a> {
    pub number: usize,
    pub text: &'a str,
}

#[derive(Debug, PartialEq, Eq)]
pub struct DiffRow<'a> {
    pub old: Option<Line<'a>>,
    pub current: Option<Line<'a>>,
    pub mark: Mark,
}

pub fn side_by_side<'a>(old: Option<&'a str>, current: &'a str) -> Vec<DiffRow<'a>> {
    let Some(old) = old.filter(|text| !text.trim().is_empty()) else {
        return current
            .lines()
            .enumerate()
            .map(|(index, text)| DiffRow {
                old: None,
                current: Some(Line {
                    number: index + 1,
                    text,
                }),
                mark: Mark::Unchanged,
            })
            .collect();
    };
    let left: Vec<_> = old.lines().collect();
    let right: Vec<_> = current.lines().collect();
    let diff = TextDiff::from_slices(&left, &right);
    let mut rows = Vec::new();
    for operation in diff.ops() {
        let (tag, old_range, current_range) = operation.as_tag_tuple();
        let mut old_lines = old_range.map(|index| Line {
            number: index + 1,
            text: left[index],
        });
        let mut current_lines = current_range.map(|index| Line {
            number: index + 1,
            text: right[index],
        });
        for _ in 0..old_lines.len().max(current_lines.len()) {
            let old = old_lines.next();
            let current = current_lines.next();
            let mark = match (&old, &current) {
                (Some(_), None) => Mark::Removed,
                (None, Some(_)) => Mark::Added,
                _ if tag == DiffTag::Equal => Mark::Unchanged,
                _ => Mark::Changed,
            };
            rows.push(DiffRow { old, current, mark });
        }
    }
    rows
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn missing_history_does_not_mark_current_lines_as_added() {
        for old in [None, Some(""), Some(" \n ")] {
            let rows = side_by_side(old, "현재 원문\n두 번째 줄");
            assert_eq!(rows.len(), 2);
            assert!(
                rows.iter()
                    .all(|row| row.old.is_none() && row.mark == Mark::Unchanged)
            );
            assert_eq!(rows[0].current.as_ref().unwrap().text, "현재 원문");
        }
    }

    #[test]
    fn aligns_equal_lines_and_marks_all_edit_types() {
        let rows = side_by_side(
            Some("유지\n이전\n삭제\n중간\n끝"),
            "유지\n현재\n중간\n추가\n끝",
        );
        let marks: Vec<_> = rows.iter().map(|row| row.mark).collect();
        assert_eq!(
            marks,
            [
                Mark::Unchanged,
                Mark::Changed,
                Mark::Removed,
                Mark::Unchanged,
                Mark::Added,
                Mark::Unchanged
            ]
        );
        assert_eq!(rows[1].old.as_ref().unwrap().text, "이전");
        assert_eq!(rows[1].current.as_ref().unwrap().text, "현재");
        assert_eq!(rows[2].old.as_ref().unwrap().number, 3);
        assert!(rows[2].current.is_none());
        assert!(rows[4].old.is_none());
        assert_eq!(rows[4].current.as_ref().unwrap().number, 4);
    }
}
