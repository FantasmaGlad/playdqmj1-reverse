use dqmj1_link::object::elf::{Home, Kind, read};

use crate::support::{TestResult, refuses};
use crate::world::value_of;

#[test]
fn an_object_is_read_whole() -> TestResult {
    let elf = read(&value_of().build())?;
    assert_eq!(elf.kind, Kind::Relocatable);
    let section = &elf.sections[1];
    assert_eq!(
        (section.name.as_str(), section.size, section.align),
        (".text.value_of", 12, 4)
    );
    assert_eq!(section.relocations.len(), 1);
    let target = &elf.symbols[section.relocations[0].symbol];
    assert_eq!(
        (target.name.as_str(), target.home),
        ("tail", Home::Undefined)
    );
    let own = elf.symbols.iter().find(|symbol| symbol.name == "value_of");
    assert_eq!(
        own.map(|own| (own.home, own.size)),
        Some((Home::Section(1), 12))
    );
    Ok(())
}

#[test]
fn an_object_cut_anywhere_is_refused() {
    let whole = value_of().build();
    for size in 0..whole.len() {
        assert!(read(&whole[..size]).is_err(), "{size}");
    }
}

#[test]
fn no_field_of_an_object_can_break_the_reader() {
    let whole = value_of().build();
    for place in 0..whole.len() {
        for value in [0, 1, 0x7F, 0x80, 0xFF] {
            let mut bytes = whole.clone();
            bytes[place] = value;
            if let Ok(elf) = read(&bytes) {
                for section in &elf.sections {
                    for relocation in &section.relocations {
                        assert!(relocation.offset + 4 <= section.size);
                        assert!(relocation.symbol < elf.symbols.len());
                    }
                }
            }
        }
    }
}

#[test]
fn a_field_that_lies_is_named() -> TestResult {
    let whole = value_of().build();
    let table = u32::from_le_bytes(*whole[0x20..].first_chunk().ok_or("cut")?) as usize;
    let relocations = table + 3 * 40;
    let count = whole[0x30];
    assert_eq!(count, 6);
    for (place, value, expected) in [
        (0, 0, "not a 32-bit"),
        (4, 2, "not a 32-bit"),
        (0x12, 3, "not a 32-bit"),
        (0x10, 3, "neither an object"),
        (0x2E, 64, "section table is not readable"),
        (0x30, 0, "section table is not readable"),
        (0x32, 1, "section names are missing"),
        (table + 40 + 0x13, 0x7F, "section 1 is outside"),
        (table + 40 + 0x20, 3, "section 1 is outside"),
        (table + 40 + 3, 0x7F, "section 1 has no readable name"),
        (relocations - 40 + 4, 4, "holds explicit addends"),
        (relocations - 40 + 0x1C, 99, "is not readable"),
        (relocations - 40 + 0x24, 12, "is not readable"),
        (relocations + 0x24, 24, "symbol table is not readable"),
        (relocations + 0x18, 1, "symbol names are missing"),
    ] {
        let mut bytes = whole.clone();
        bytes[place] = value;
        refuses(read(&bytes), expected)?;
    }
    let mut far = value_of();
    far.pieces[0].relocations[0].0 = 9;
    refuses(read(&far.build()), "is outside its section")?;
    let mut shared = value_of();
    shared.names[0].home = 0xFFF2;
    refuses(read(&shared.build()), "symbol 2 is not readable")?;
    Ok(())
}
