use std::error::Error;
use std::fs;

use dqmj1_extract::digest::sha256_hex;
use playdqmj1_core::nds::Rom;

const SCRIPT: &str = include_str!("../../../ghidra/ImportDqmj1Eur.java");
const OVERLAY_FACTS: &str = include_str!("../../../map/overlay1/facts.json");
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

fn base(name: &str) -> Result<u32, Box<dyn Error>> {
    let (_, value) = SCRIPT.split_once(&format!(" {name} = 0x")).ok_or("base")?;
    let (digits, _) = value.split_once("L;").ok_or("base")?;
    Ok(u32::from_str_radix(digits, 16)?)
}

fn images() -> Result<Vec<(usize, &'static str)>, Box<dyn Error>> {
    let images = SCRIPT.split("= new Image(").skip(1);
    images
        .map(|image| {
            let (size, rest) = image.split_once(", \"").ok_or("size")?;
            let (sha256, _) = rest.split_once('"').ok_or("SHA-256")?;
            Ok((size.trim().parse()?, sha256))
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
fn the_overlay_is_that_of_the_map() -> Result<(), Box<dyn Error>> {
    let (size, sha256) = *images()?.last().ok_or("image")?;
    let address = base("OVL_BASE")?;
    let image =
        format!("\"sha256\": \"{sha256}\", \"address\": \"{address:#010x}\", \"size\": {size},");
    assert!(OVERLAY_FACTS.contains(&image), "{image}");
    Ok(())
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn every_symbol_is_the_entry_of_a_called_function() -> Result<(), Box<dyn Error>> {
    let path = std::env::var_os("PLAYDQMJ1_ROM_EUR").ok_or("PLAYDQMJ1_ROM_EUR is not set")?;
    let bytes = fs::read(path)?;
    let rom = Rom::parse(&bytes)?;
    let (arm9_base, overlay_base) = (base("ARM9_BASE")?, base("OVL_BASE")?);
    assert_eq!(rom.header().arm9.ram_address, arm9_base);
    let mut in_arm9: Vec<u32> = called_from(arm9_base, rom.arm9()?).collect();
    let mut in_battle = in_arm9.clone();
    for overlay in rom.arm9_overlays() {
        assert_eq!(overlay.ram_address, overlay_base);
        let called: Vec<u32> = called_from(overlay_base, rom.overlay_bytes(overlay)?).collect();
        if overlay.id == BATTLE_OVERLAY {
            in_battle.extend(&called);
        }
        in_arm9.extend(called);
    }
    let lost = symbols()?.into_iter().filter(|(address, _)| {
        let calls = if *address < overlay_base {
            &in_arm9
        } else {
            &in_battle
        };
        !calls.contains(address)
    });
    assert_eq!(lost.collect::<Vec<_>>(), []);
    Ok(())
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn the_script_accepts_the_files_of_the_rom_only() -> Result<(), Box<dyn Error>> {
    let path = std::env::var_os("PLAYDQMJ1_ROM_EUR").ok_or("PLAYDQMJ1_ROM_EUR is not set")?;
    let bytes = fs::read(path)?;
    let rom = Rom::parse(&bytes)?;
    let mut overlays = rom.arm9_overlays().iter();
    let battle = overlays.find(|overlay| overlay.id == BATTLE_OVERLAY);
    let files = [rom.arm9()?, rom.overlay_bytes(battle.ok_or("overlay")?)?];
    let digests = files.map(sha256_hex);
    let expected = files.iter().zip(&digests);
    let expected: Vec<_> = expected
        .map(|(file, digest)| (file.len(), digest.as_str()))
        .collect();
    assert_eq!(images()?, expected);
    Ok(())
}
