use std::error::Error;
use std::fs;

use playdqmj1_core::nds::Rom;

const SCRIPT: &str = include_str!("../../../ghidra/ImportDqmj1Eur.java");
const ARM9_BASE: u32 = 0x0200_0000;
const OVERLAY_BASE: u32 = 0x0218_4B40;
const BATTLE_OVERLAY: u32 = 1;
const LINKED_BRANCH: u8 = 0xEB;

fn symbols() -> Result<Vec<(u32, &'static str)>, Box<dyn Error>> {
    let calls = SCRIPT.split("map.put(0x").skip(1);
    calls
        .map(|call| {
            let (address, rest) = call.split_once("L, \"").ok_or("address")?;
            let (name, _) = rest.split_once('"').ok_or("name")?;
            Ok((u32::from_str_radix(address, 16)?, name))
        })
        .collect()
}

fn called_from(base: u32, program: &[u8]) -> impl Iterator<Item = u32> {
    let words = program.as_chunks::<4>().0;
    (base..)
        .step_by(4)
        .zip(words)
        .filter(|(_, word)| word[3] == LINKED_BRANCH)
        .map(|(address, &[low, middle, high, _])| {
            let offset = i32::from_le_bytes([0, low, middle, high]) >> 6;
            address.wrapping_add(8).wrapping_add_signed(offset)
        })
}

#[test]
fn every_symbol_has_its_own_name_and_address() -> Result<(), Box<dyn Error>> {
    let symbols = symbols()?;
    assert!(symbols.len() > 20);
    for (index, (address, name)) in symbols.iter().enumerate() {
        let others = symbols.iter().skip(index + 1);
        assert!(address % 4 == 0, "{name}");
        assert!(
            others
                .clone()
                .all(|other| other.0 != *address && other.1 != *name)
        );
    }
    Ok(())
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn every_symbol_is_the_entry_of_a_called_function() -> Result<(), Box<dyn Error>> {
    let path = std::env::var_os("PLAYDQMJ1_ROM_EUR").ok_or("PLAYDQMJ1_ROM_EUR is not set")?;
    let bytes = fs::read(path)?;
    let rom = Rom::parse(&bytes)?;
    let mut in_arm9: Vec<u32> = called_from(ARM9_BASE, rom.arm9()?).collect();
    let mut in_battle = in_arm9.clone();
    for overlay in rom.arm9_overlays() {
        assert_eq!(overlay.ram_address, OVERLAY_BASE);
        let called: Vec<u32> = called_from(OVERLAY_BASE, rom.overlay_bytes(overlay)?).collect();
        if overlay.id == BATTLE_OVERLAY {
            in_battle.extend(&called);
        }
        in_arm9.extend(called);
    }
    let lost = symbols()?.into_iter().filter(|(address, _)| {
        let calls = if *address < OVERLAY_BASE {
            &in_arm9
        } else {
            &in_battle
        };
        !calls.contains(address)
    });
    assert_eq!(lost.collect::<Vec<_>>(), []);
    Ok(())
}
