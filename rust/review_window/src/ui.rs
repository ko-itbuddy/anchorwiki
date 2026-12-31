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
        "AnchorWiki 검토",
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
    for path in font_candidates() {
        let Ok(bytes) = fs::read(path) else { continue };
        let candidate = (0..32)
            .filter_map(|index| {
                FontRef::try_from_slice_and_index(&bytes, index)
                    .ok()
                    .map(|font| (index, font))
            })
            .find(|(_, font)| {
                ['한', '맞', '반', '건']
                    .iter()
                    .all(|ch| font.glyph_id(*ch).0 != 0)
            });
        let Some((index, font)) = candidate else {
            continue;
        };
        let missing = items
            .iter()
            .flat_map(ReviewItem::cjk_chars)
            .filter(|ch| font.glyph_id(*ch).0 == 0)
            .collect();
        let mut fonts = FontDefinitions::default();
        let mut system = FontData::from_owned(bytes);
        system.index = index;
        fonts
            .font_data
            .insert("system-korean".into(), system.into());
        for family in [FontFamily::Proportional, FontFamily::Monospace] {
            fonts
                .families
                .entry(family)
                .or_default()
                .push("system-korean".into());
        }
        context.set_fonts(fonts);
        return Some(missing);
    }
    None
}

fn font_candidates() -> Vec<PathBuf> {
    if cfg!(target_os = "macos") {
        return [
            "/System/Library/Fonts/AppleSDGothicNeo.ttc",
            "/Library/Fonts/AppleSDGothicNeo.ttc",
        ]
        .map(PathBuf::from)
        .into();
    }
    if cfg!(target_os = "windows") {
        let windows = std::env::var_os("SystemRoot").unwrap_or_else(|| r"C:\Windows".into());
        return vec![PathBuf::from(windows).join("Fonts").join("malgun.ttf")];
    }
    let mut fonts = Vec::new();
    find_linux_fonts(Path::new("/usr/share/fonts"), 4, &mut fonts);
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

fn find_linux_fonts(directory: &Path, depth: u8, fonts: &mut Vec<PathBuf>) {
    let Ok(entries) = fs::read_dir(directory) else {
        return;
    };
    for entry in entries.flatten() {
        let name = entry.file_name();
        let name = name.to_string_lossy();
        let path = entry.path();
        if ["NotoSansCJK", "NanumGothic"]
            .iter()
            .any(|prefix| name.starts_with(prefix))
            && [".ttf", ".ttc", ".otf"]
                .iter()
                .any(|suffix| name.ends_with(suffix))
            && path.is_file()
        {
            fonts.push(path);
        } else if depth > 0 && entry.file_type().is_ok_and(|kind| kind.is_dir()) {
            find_linux_fonts(&path, depth - 1, fonts);
        }
    }
}
