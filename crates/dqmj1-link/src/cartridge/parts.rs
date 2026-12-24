use playdqmj1_core::nds::{FatEntry, Header};

use super::FOOTER_BYTES;
use crate::LinkError;

pub const PART_ALIGNMENT: u32 = 0x200;
const BANNER_BYTES: u32 = 0x840;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Content {
    Header,
    Program,
    Overlays,
    Arm7,
    Names,
    Allocations,
    Banner,
    File(usize),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Part {
    pub content: Content,
    pub start: u32,
    pub size: u32,
}

pub fn parts(header: &Header, files: &[FatEntry]) -> Result<Vec<Part>, LinkError> {
    if header.arm7_overlay.size != 0 {
        return Err(LinkError::refused("the ARM7 has overlays"));
    }
    let program = header.arm9.size.saturating_add(FOOTER_BYTES);
    let fixed = [
        (Content::Header, 0, header.header_size),
        (Content::Program, header.arm9.rom_offset, program),
        (
            Content::Overlays,
            header.arm9_overlay.offset,
            header.arm9_overlay.size,
        ),
        (Content::Arm7, header.arm7.rom_offset, header.arm7.size),
        (Content::Names, header.fnt.offset, header.fnt.size),
        (Content::Allocations, header.fat.offset, header.fat.size),
        (Content::Banner, header.icon_banner_offset, BANNER_BYTES),
    ];
    let files = files.iter().enumerate().map(|(id, file)| {
        let size = file.end.saturating_sub(file.start);
        (Content::File(id), file.start, size)
    });
    let mut parts: Vec<Part> = fixed
        .into_iter()
        .chain(files)
        .map(|(content, start, size)| Part {
            content,
            start,
            size,
        })
        .collect();
    parts.sort_by_key(|part| (part.start, part.size));
    match parts.first() {
        Some(first) if first.content == Content::Header => Ok(parts),
        _ => Err(LinkError::refused("the ROM does not start with its header")),
    }
}

pub fn positions(parts: &[Part], size: impl Fn(&Part) -> u32) -> Result<Vec<u32>, LinkError> {
    let mut end = 0_u32;
    let mut positions = Vec::with_capacity(parts.len());
    for part in parts {
        let start = end.checked_next_multiple_of(PART_ALIGNMENT);
        let next = start.and_then(|start| start.checked_add(size(part)));
        let (Some(start), Some(next)) = (start, next) else {
            return Err(LinkError::refused("the parts are larger than any ROM"));
        };
        positions.push(start);
        end = next;
    }
    Ok(positions)
}
