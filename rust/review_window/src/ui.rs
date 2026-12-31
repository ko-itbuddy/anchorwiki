use std::cell::RefCell;
use std::collections::HashSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::rc::Rc;

use ab_glyph::{Font, FontRef};
use eframe::egui::{self, Color32, FontData, FontDefinitions, FontFamily, RichText};

use crate::diff::{self, Line, Mark};
use crate::model::{Excerpt, ReviewItem, ReviewSession, Verdict};

pub fn open(items: Vec<ReviewItem>) -> eframe::Result<Option<Vec<Verdict>>> {
    let saved = Rc::new(RefCell::new(None));
    let output = Rc::clone(&saved);
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_inner_size([960.0, 720.0])
            .with_min_inner_size([560.0, 420.0]),
        ..Default::default()
    };
    eframe::run_native(
        "Gungye Wiki 검토",
        options,
        Box::new(move |context| {
            let missing_glyphs = install_font(&context.egui_ctx, &items);
            let session = ReviewSession::new(items, |ch| {
                missing_glyphs
                    .as_ref()
                    .is_some_and(|missing| !missing.contains(&ch))
            });
            Ok(Box::new(Window {
                session,
                saved: output,
                reason: String::new(),
                cjk_font_loaded: missing_glyphs.is_some(),
            }))
        }),
    )?;
    Ok(saved.take())
}

struct Window {
    session: ReviewSession,
    saved: Rc<RefCell<Option<Vec<Verdict>>>>,
    reason: String,
    cjk_font_loaded: bool,
}

impl eframe::App for Window {
    fn update(&mut self, context: &egui::Context, _frame: &mut eframe::Frame) {
        egui::CentralPanel::default().show(context, |ui| {
            if !self.cjk_font_loaded || self.session.current_missing_glyphs() {
                ui.label("Install a Korean or CJK font that covers the text in this item.");
            }
            ui.with_layout(egui::Layout::bottom_up(egui::Align::LEFT), |ui| {
                if ui
                    .add_enabled(
                        self.session.decision_count() > 0,
                        egui::Button::new(format!("판정 {}건 저장하고 닫기", self.session.decision_count())),
                    )
                    .clicked()
                {
                    self.saved.replace(Some(self.session.take_verdicts()));
                    context.send_viewport_cmd(egui::ViewportCommand::Close);
                    return;
                }
                let Some(item) = self.session.current() else {
                    ui.label("검토할 항목이 없습니다.");
                    return;
                };
                ui.separator();
                let buttons = ui.horizontal(|ui| {
                    let has_reason = !self.reason.trim().is_empty();
                    let confirm = ui.add_enabled(
                        self.session.can_confirm(&self.reason).is_ok(),
                        egui::Button::new("맞음"),
                    );
                    let refute = ui.add_enabled(has_reason, egui::Button::new("반박"));
                    let skip = ui.button("건너뛰기");
                    (confirm.clicked(), refute.clicked(), skip.clicked())
                });
                ui.add(
                    egui::TextEdit::singleline(&mut self.reason)
                        .font(egui::TextStyle::Body)
                        .desired_width(f32::INFINITY)
                        .hint_text("판정 사유"),
                );
                ui.separator();
                ui.with_layout(egui::Layout::top_down(egui::Align::LEFT), |ui| {
                    egui::ScrollArea::vertical().id_salt(&item.row_key).show(ui, |ui| {
                        ui.heading(&item.statement);
                        for excerpt in &item.evidence {
                            show_excerpt(ui, excerpt);
                        }
                        if !item.has_displayable_evidence() {
                            ui.label("현재 근거를 모두 확인할 수 있을 때 맞음으로 판정할 수 있습니다.");
                        }
                        ui.weak(&item.row_key);
                    });
                });
                match buttons.inner {
                    (true, _, _) if self.session.confirm_current(&self.reason).is_ok() => self.reason.clear(),
                    (_, true, _) if self.session.refute_current(&self.reason).is_ok() => self.reason.clear(),
                    (_, _, true) => {
                        self.session.skip_current();
                        self.reason.clear();
                    }
                    _ => {}
                }
            });
        });
    }
}

fn show_excerpt(ui: &mut egui::Ui, excerpt: &Excerpt) {
    ui.add_space(8.0);
    ui.strong(&excerpt.source);
    if !excerpt.changed {
        if excerpt.text.trim().is_empty() {
            ui.label("근거를 읽을 수 없습니다.");
        } else {
            ui.label(&excerpt.text);
        }
        return;
    }
    ui.columns(2, |columns| {
        columns[0].strong("이전 원문");
        columns[1].strong("현재 원문");
        if excerpt
            .old_text
            .as_deref()
            .is_none_or(|text| text.trim().is_empty())
        {
            columns[0].weak("이전 원문을 읽을 수 없습니다. Historical text is unavailable.");
        }
        if excerpt.current_text.is_none() {
            columns[1].weak("현재 원문을 읽을 수 없습니다.");
        }
    });
    let rows = diff::side_by_side(
        excerpt.old_text.as_deref(),
        excerpt.current_text.as_deref().unwrap_or_default(),
    );
    for row in rows {
        ui.columns(2, |columns| {
            show_line(&mut columns[0], row.old.as_ref(), row.mark);
            show_line(&mut columns[1], row.current.as_ref(), row.mark);
        });
    }
}

fn show_line(ui: &mut egui::Ui, line: Option<&Line<'_>>, mark: Mark) {
    let Some(line) = line else { return };
    let (symbol, background) = match mark {
        Mark::Unchanged => (" ", Color32::TRANSPARENT),
        Mark::Added => ("+", Color32::from_rgba_unmultiplied(40, 160, 80, 50)),
        Mark::Removed => ("−", Color32::from_rgba_unmultiplied(200, 70, 70, 50)),
        Mark::Changed => ("~", Color32::from_rgba_unmultiplied(200, 150, 40, 65)),
    };
    ui.label(
        RichText::new(format!("{symbol} {:>4}  {}", line.number, line.text))
            .monospace()
            .background_color(background),
    );
}

fn install_font(context: &egui::Context, items: &[ReviewItem]) -> Option<HashSet<char>> {
    for path in korean_font_candidates() {
        let Ok(bytes) = fs::read(&path) else { continue };
        let candidate = font_faces(&path, &bytes).find(|(_, font)| {
            ['한', '맞', '반', '건']
                .into_iter()
                .all(|ch| font.glyph_id(ch).0 != 0)
        });
        let Some((index, font)) = candidate else {
            continue;
        };
        let mut remaining: HashSet<char> = items
            .iter()
            .flat_map(ReviewItem::cjk_chars)
            .filter(|ch| font.glyph_id(*ch).0 == 0)
            .collect();
        let mut fonts = FontDefinitions::default();
        register_font(&mut fonts, "system-korean".into(), bytes, index);
        if !remaining.is_empty() {
            register_cjk_fallbacks(&mut fonts, &mut remaining);
        }
        context.set_fonts(fonts);
        return Some(remaining);
    }
    None
}

fn font_faces<'a>(path: &Path, bytes: &'a [u8]) -> impl Iterator<Item = (u32, FontRef<'a>)> {
    let count = if path
        .extension()
        .is_some_and(|extension| extension.eq_ignore_ascii_case("ttc"))
    {
        32
    } else {
        1
    };
    (0..count).filter_map(move |index| {
        FontRef::try_from_slice_and_index(bytes, index)
            .ok()
            .map(|font| (index, font))
    })
}

fn register_font(fonts: &mut FontDefinitions, name: String, bytes: Vec<u8>, index: u32) {
    let mut data = FontData::from_owned(bytes);
    data.index = index;
    fonts.font_data.insert(name.clone(), data.into());
    for family in [FontFamily::Proportional, FontFamily::Monospace] {
        fonts.families.entry(family).or_default().push(name.clone());
    }
}

fn register_cjk_fallbacks(fonts: &mut FontDefinitions, remaining: &mut HashSet<char>) {
    let mut next = 0;
    for path in supplemental_font_candidates() {
        let Ok(bytes) = fs::read(&path) else { continue };
        let mut faces = Vec::new();
        for (index, font) in font_faces(&path, &bytes) {
            let before = remaining.len();
            remaining.retain(|ch| font.glyph_id(*ch).0 == 0);
            if remaining.len() < before {
                faces.push(index);
            }
            if remaining.is_empty() {
                break;
            }
        }
        if let Some((&last, others)) = faces.split_last() {
            for &index in others {
                register_font(fonts, format!("system-cjk-{next}"), bytes.clone(), index);
                next += 1;
            }
            register_font(fonts, format!("system-cjk-{next}"), bytes, last);
            next += 1;
        }
        if remaining.is_empty() {
            break;
        }
    }
}

const LINUX_KOREAN_PREFIXES: &[&str] = &["NotoSansCJK", "NanumGothic"];

fn korean_font_candidates() -> Vec<PathBuf> {
    if cfg!(target_os = "macos") {
        return [
            "/System/Library/Fonts/AppleSDGothicNeo.ttc",
            "/Library/Fonts/AppleSDGothicNeo.ttc",
        ]
        .map(PathBuf::from)
        .into();
    }
    if cfg!(target_os = "windows") {
        return vec![windows_fonts().join("malgun.ttf")];
    }
    linux_font_candidates(LINUX_KOREAN_PREFIXES)
}

fn supplemental_font_candidates() -> Vec<PathBuf> {
    if cfg!(target_os = "macos") {
        return [
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "/System/Library/Fonts/Supplemental/Songti.ttc",
            "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
            "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        ]
        .map(PathBuf::from)
        .into();
    }
    if cfg!(target_os = "windows") {
        let directory = windows_fonts();
        return [
            "msyh.ttc",
            "simsun.ttc",
            "YuGothR.ttc",
            "meiryo.ttc",
            "mingliu.ttc",
        ]
        .map(|name| directory.join(name))
        .into();
    }
    linux_font_candidates(&[
        "NotoSansCJK",
        "NanumGothic",
        "DroidSansFallback",
        "WenQuanYi",
        "IPAGothic",
        "VL-Gothic",
    ])
}

fn windows_fonts() -> PathBuf {
    let windows = std::env::var_os("SystemRoot").unwrap_or_else(|| r"C:\Windows".into());
    PathBuf::from(windows).join("Fonts")
}

fn linux_font_candidates(prefixes: &[&str]) -> Vec<PathBuf> {
    let mut fonts = Vec::new();
    for directory in ["/usr/share/fonts", "/usr/local/share/fonts"] {
        find_linux_fonts(Path::new(directory), prefixes, &mut fonts);
    }
    fonts.sort_by_key(|path| {
        let name = path.file_name().unwrap_or_default().to_string_lossy();
        (
            !name.contains("KR") && !name.starts_with("Nanum"),
            !name.contains("Regular"),
            path.clone(),
        )
    });
    fonts
}

fn find_linux_fonts(directory: &Path, prefixes: &[&str], fonts: &mut Vec<PathBuf>) {
    let Ok(entries) = fs::read_dir(directory) else {
        return;
    };
    for entry in entries.flatten() {
        let name = entry.file_name();
        let name = name.to_string_lossy();
        let path = entry.path();
        if prefixes.iter().any(|prefix| name.starts_with(prefix))
            && [".ttf", ".ttc", ".otf"]
                .iter()
                .any(|suffix| name.ends_with(suffix))
            && path.is_file()
        {
            fonts.push(path);
        } else if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
            find_linux_fonts(&path, prefixes, fonts);
        }
    }
}

#[cfg(all(test, target_os = "macos"))]
mod tests {
    use super::*;
    use crate::model::ConfirmBlocked;

    fn item(ch: char) -> ReviewItem {
        ReviewItem {
            row_key: "node:example".into(),
            row_sha256: "digest".into(),
            next_round: 1,
            statement: ch.to_string(),
            evidence: vec![Excerpt {
                source: "document".into(),
                text: "excerpt".into(),
                old_text: None,
                current_text: None,
                changed: false,
            }],
            evidence_ok: true,
        }
    }

    #[test]
    fn mac_cjk_fallback_allows_confirmation() {
        let ch = '丌';
        let primary = fs::read("/System/Library/Fonts/AppleSDGothicNeo.ttc").unwrap();
        let songti = fs::read("/System/Library/Fonts/Supplemental/Songti.ttc").unwrap();
        assert_eq!(FontRef::try_from_slice(&primary).unwrap().glyph_id(ch).0, 0);
        assert_ne!(FontRef::try_from_slice(&songti).unwrap().glyph_id(ch).0, 0);

        let context = egui::Context::default();
        let items = vec![item(ch)];
        let missing = install_font(&context, &items).unwrap();
        assert!(missing.is_empty());
        let _ = context.run(egui::RawInput::default(), |context| {
            context.fonts_mut(|fonts| {
                for family in [FontFamily::Proportional, FontFamily::Monospace] {
                    assert!(fonts.has_glyph(&egui::FontId::new(14.0, family), ch));
                }
            });
        });
        let mut session = ReviewSession::new(items, |ch| !missing.contains(&ch));
        session.confirm_current("read").unwrap();
    }

    #[test]
    fn mac_uncovered_cjk_glyph_blocks_confirmation() {
        let ch = '\u{323af}';
        let context = egui::Context::default();
        let items = vec![item(ch)];
        let missing = install_font(&context, &items).unwrap();
        assert_eq!(missing, HashSet::from([ch]));
        let mut session = ReviewSession::new(items, |ch| !missing.contains(&ch));
        assert_eq!(
            session.confirm_current("read"),
            Err(ConfirmBlocked::MissingGlyphs)
        );
    }
}
