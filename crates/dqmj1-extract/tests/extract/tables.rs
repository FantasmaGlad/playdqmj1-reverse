use std::path::Path;

use dqmj1_extract::ExtractError;
use dqmj1_extract::digest::sha256_hex;
use dqmj1_extract::tables::{ARM9_BONUS_TABLE, MANIFEST, NITROFS_TABLES, write_tables_bytes};
use playdqmj1_core::nds::{NdsError, Region, RegionProfile};

use crate::support::{ARM9_RAM, RomBuilder, Scratch, TestResult, read_tree};

const BONUSES: &[u8; 24] = b"twenty-four bonus bytes.";

fn rom_with_tables() -> TestResult<RomBuilder> {
    let location = RegionProfile::from_game_code(*b"AJRP")?
        .skill_bonuses
        .ok_or("no bonus table")?;
    let mut builder = RomBuilder::new();
    builder
        .arm9
        .resize(usize::try_from(location.ram_address - ARM9_RAM)?, 0);
    builder.arm9.extend_from_slice(BONUSES);
    for name in NITROFS_TABLES {
        builder = builder.file(name, format!("content of {name}").as_bytes());
    }
    Ok(builder)
}

fn refusal(builder: &RomBuilder, scratch: &Scratch) -> TestResult<ExtractError> {
    match write_tables_bytes(&builder.build()?, &scratch.join("tables")) {
        Ok(report) => Err(format!("accepted: {report:?}").into()),
        Err(err) => Ok(err),
    }
}

#[test]
fn the_directory_holds_the_nine_tables_and_their_manifest() -> TestResult {
    let scratch = Scratch::new("tables")?;
    let rom = rom_with_tables()?.build()?;
    let report = write_tables_bytes(&rom, &scratch.join("tables"))?;
    let mut tree = read_tree(&scratch.join("tables"))?;
    let manifest = String::from_utf8(tree.remove(Path::new(MANIFEST)).ok_or("manifest")?)?;
    assert_eq!(tree.len(), 9);
    assert_eq!(tree[Path::new(ARM9_BONUS_TABLE)], BONUSES);
    for name in NITROFS_TABLES {
        assert_eq!(
            tree[Path::new(name)],
            format!("content of {name}").as_bytes()
        );
    }
    assert_eq!(report.region, Region::Eur);
    let mut expected = format!(
        "{{\n  \"region\": \"EUR\",\n  \"rom_sha256\": \"{}\",\n  \"files\": [\n",
        sha256_hex(&rom)
    );
    let lines: Vec<String> = tree
        .iter()
        .map(|(path, data)| {
            let (size, digest) = (data.len(), sha256_hex(data));
            let name = path.display();
            format!("    {{ \"name\": \"{name}\", \"size\": {size}, \"sha256\": \"{digest}\" }}")
        })
        .collect();
    expected.push_str(&lines.join(",\n"));
    expected.push_str("\n  ]\n}\n");
    assert_eq!(manifest, expected);
    Ok(())
}

#[test]
fn a_region_without_a_known_bonus_table_writes_nothing() -> TestResult {
    for (game_code, region, name) in [
        (*b"AJRE", Region::Usa, "USA"),
        (*b"AJRJ", Region::Jpn, "JPN"),
    ] {
        let scratch = Scratch::new("region")?;
        let mut builder = rom_with_tables()?;
        builder.game_code = game_code;
        let err = refusal(&builder, &scratch)?;
        assert!(matches!(err, ExtractError::BonusTableUnknown(found) if found == region));
        let message = format!("the address of the skill bonus table is unknown for the {name} ROM");
        assert_eq!(err.to_string(), message);
        assert!(scratch.is_empty()?);
    }
    Ok(())
}

#[test]
fn a_missing_table_writes_nothing() -> TestResult {
    for missing in NITROFS_TABLES {
        let scratch = Scratch::new("missing")?;
        let mut builder = rom_with_tables()?;
        builder.files.retain(|(name, _)| name != missing);
        let err = refusal(&builder, &scratch)?;
        assert!(matches!(err, ExtractError::TableMissing(name) if name == missing));
        assert!(scratch.is_empty()?);
    }
    Ok(())
}

#[test]
fn a_bonus_table_outside_the_program_writes_nothing() -> TestResult {
    let scratch = Scratch::new("outside")?;
    let mut builder = rom_with_tables()?;
    builder.arm9.pop();
    let err = refusal(&builder, &scratch)?;
    assert!(matches!(
        err,
        ExtractError::Nds(NdsError::InvalidRange {
            section: "arm9 table",
            ..
        })
    ));
    assert!(scratch.is_empty()?);
    Ok(())
}
