use playdqmj1_core::nds::Rom;
use playdqmj1_core::nds::header::BinarySection;

use super::{Image, Module, Processor};
use crate::MapError;

const PARAMETER_WINDOW: usize = 0x1000;
const PARAMETER_WORDS: usize = 5;
const COPY_BYTES: usize = 12;
const WORD: usize = 4;

#[derive(Debug, Clone, Copy)]
struct Parameters {
    list: usize,
    copied: usize,
    zeroed: u32,
}

pub fn split<'a>(rom: &Rom<'a>) -> Result<Vec<Image<'a>>, MapError> {
    let header = rom.header();
    let mut images = unpack(Processor::Arm9, &header.arm9, rom.arm9()?)?;
    for overlay in rom.arm9_overlays() {
        let module = Module::overlay(overlay.id).ok_or(MapError::UnknownOverlay(overlay.id))?;
        let bytes = rom.overlay_bytes(overlay)?;
        if overlay.is_compressed() || bytes.len() != overlay.ram_size as usize {
            return Err(MapError::UnreadableOverlay(overlay.id));
        }
        images.push(Image {
            module,
            address: overlay.ram_address,
            bytes,
            zeroed: overlay.bss_size,
        });
    }
    images.extend(unpack(Processor::Arm7, &header.arm7, rom.arm7()?)?);
    if !rom.arm7_overlays().is_empty() {
        return Err(MapError::UnknownOverlay(0));
    }
    images.sort_by_key(|image| image.module);
    require_apart(&images)?;
    Ok(images)
}

fn unpack<'a>(
    processor: Processor,
    section: &BinarySection,
    file: &'a [u8],
) -> Result<Vec<Image<'a>>, MapError> {
    let unknown = || MapError::NoStartParameters(processor);
    let base = section.ram_address;
    let parameters = find_parameters(base, file).ok_or_else(unknown)?;
    let (resident, rest) = file
        .split_at_checked(parameters.copied)
        .ok_or_else(unknown)?;
    let list = file.get(parameters.list..).ok_or_else(unknown)?;
    let module = match processor {
        Processor::Arm9 => Module::Arm9,
        Processor::Arm7 => Module::Arm7,
    };
    let mut images = vec![Image {
        module,
        address: base,
        bytes: resident,
        zeroed: parameters.zeroed,
    }];
    let mut rest = rest;
    for entry in list.as_chunks::<COPY_BYTES>().0 {
        let [address, size, zeroed] = words(entry).ok_or_else(unknown)?;
        let (bytes, after) = rest.split_at_checked(size as usize).ok_or_else(unknown)?;
        images.push(Image {
            module: Module::copied_to(processor, address)
                .ok_or(MapError::UnknownCopy(processor, address))?,
            address,
            bytes,
            zeroed,
        });
        rest = after;
    }
    Ok(images)
}

fn words<const N: usize>(bytes: &[u8]) -> Option<[u32; N]> {
    let mut found = [0; N];
    for (index, word) in found.iter_mut().enumerate() {
        *word = u32::from_le_bytes(*bytes.get(index * WORD..)?.first_chunk()?);
    }
    Some(found)
}

fn find_parameters(base: u32, file: &[u8]) -> Option<Parameters> {
    let window = file.len().min(PARAMETER_WINDOW);
    let mut found = (0..window)
        .step_by(WORD)
        .filter_map(|offset| parameters_at(base, file, offset));
    let parameters = found.next()?;
    found.next().is_none().then_some(parameters)
}

fn parameters_at(base: u32, file: &[u8], offset: usize) -> Option<Parameters> {
    let [list, list_end, copied, zeroed, zeroed_end]: [u32; PARAMETER_WORDS] =
        words(file.get(offset..)?)?;
    let within = |address: u32| address.checked_sub(base).map(|offset| offset as usize);
    let (list, list_end, copied) = (within(list)?, within(list_end)?, within(copied)?);
    let entries = list_end.checked_sub(list)?;
    let aligned = [list, copied].iter().all(|offset| offset % WORD == 0);
    if !aligned || list_end != file.len() || entries == 0 || entries % COPY_BYTES != 0 {
        return None;
    }
    let mut total = 0_usize;
    for entry in file.get(list..)?.as_chunks::<COPY_BYTES>().0 {
        let [_, size, _] = words(entry)?;
        total = total.checked_add(size as usize)?;
    }
    let consistent = copied.checked_add(total)? == list && within(zeroed)? == copied;
    consistent.then_some(Parameters {
        list,
        copied,
        zeroed: zeroed_end.checked_sub(zeroed)?,
    })
}

fn require_apart(images: &[Image<'_>]) -> Result<(), MapError> {
    for (index, image) in images.iter().enumerate() {
        let sized = u64::from(image.address) + image.bytes.len() as u64 + u64::from(image.zeroed);
        if image.bytes.is_empty() || image.address % 4 != 0 || sized > u64::from(u32::MAX) {
            return Err(MapError::UnreadableImage(image.module));
        }
        for other in images.iter().skip(index + 1) {
            let apart = image.memory_end() <= other.address || other.memory_end() <= image.address;
            if other.module == image.module || (image.module.sees(other.module) && !apart) {
                return Err(MapError::Overlap(image.module, other.module));
            }
        }
    }
    Ok(())
}
