use playdqmj1_core::nds::Rom;

use super::Refusals;
use super::evidence::Claims;
use super::ledger::Key;
use crate::MapError;
use crate::image::{Image, split};

const MAX_TEXT_BYTES: usize = 256;
const MIN_TEXT_BYTES: usize = 3;
const THUMB: u32 = 1;

pub fn check(claims: &Claims, rom: &Rom<'_>, refusals: &mut Refusals) -> Result<(), MapError> {
    let images = split(rom)?;
    let mut refuse = |note: &Key, reason: String| {
        refusals.add(note.0, format!("note on {:#010x}: {reason}", note.1));
    };
    for (entry, target) in &claims.words {
        let word = image(&images, *entry).and_then(|image| image.word(entry.1));
        if word.map(|word| word & !THUMB) != Some(target.1) {
            refuse(
                target,
                format!("{} {:#010x} holds another address", entry.0, entry.1),
            );
        }
    }
    for (note, place) in &claims.texts {
        if text(&images, *place).is_none() {
            refuse(note, format!("{} {:#010x} holds no text", place.0, place.1));
        }
    }
    let files = rom.nitrofs().entries().iter();
    let files: Vec<String> = files.map(|entry| file_name(&entry.path)).collect();
    for (note, place) in &claims.files {
        let named = text(&images, *place)
            .is_some_and(|text| files.iter().any(|file| names(&file_name(text), file)));
        if !named {
            refuse(note, format!("{} {:#010x} names no file", place.0, place.1));
        }
    }
    Ok(())
}

fn image<'i, 'a>(images: &'i [Image<'a>], place: Key) -> Option<&'i Image<'a>> {
    images.iter().find(|image| image.module == place.0)
}

fn text<'a>(images: &[Image<'a>], place: Key) -> Option<&'a str> {
    let image = image(images, place)?;
    let offset = place.1.checked_sub(image.address)?;
    let bytes = image.bytes.get(offset as usize..)?;
    let end = bytes
        .iter()
        .take(MAX_TEXT_BYTES)
        .position(|byte| *byte == 0)?;
    let text = str::from_utf8(bytes.get(..end)?).ok()?;
    let printable = text
        .bytes()
        .all(|byte| byte.is_ascii_graphic() || b" \t\r\n".contains(&byte));
    (printable && end >= MIN_TEXT_BYTES).then_some(text)
}

fn file_name(path: &str) -> String {
    path.rsplit('/').next().unwrap_or(path).to_ascii_lowercase()
}

fn names(format: &str, file: &str) -> bool {
    if format.contains('.') {
        return matches(format.as_bytes(), file.as_bytes());
    }
    let stem = file.split_once('.').map_or(file, |(stem, _)| stem);
    matches(format.as_bytes(), stem.as_bytes())
}

fn matches(format: &[u8], file: &[u8]) -> bool {
    let mut reached = vec![false; file.len() + 1];
    if let Some(start) = reached.first_mut() {
        *start = true;
    }
    let mut rest = format;
    while let Some((first, after)) = rest.split_first() {
        let mut next = vec![false; reached.len()];
        if *first == b'%' {
            let conversion = after.iter().position(u8::is_ascii_alphabetic);
            rest = conversion.map_or(&[], |index| after.split_at(index + 1).1);
            let earliest = reached.iter().position(|reached| *reached);
            for passed in next
                .iter_mut()
                .skip(earliest.map_or(usize::MAX, |start| start + 1))
            {
                *passed = true;
            }
        } else {
            rest = after;
            let passed = reached
                .iter()
                .zip(file)
                .map(|(reached, byte)| *reached && byte == first);
            for (next, passed) in next.iter_mut().skip(1).zip(passed) {
                *next = passed;
            }
        }
        reached = next;
    }
    reached.last() == Some(&true)
}
