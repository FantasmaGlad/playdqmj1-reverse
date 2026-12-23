use std::path::Path;

use dqmj1_extract::ExtractError;
use dqmj1_extract::digest::sha256_hex;
use dqmj1_extract::tables::{
    ARM9_BONUS_TABLE, MANIFEST, MIND_TABLES, NITROFS_TABLES, TablesReport, write_tables_bytes,
};
use playdqmj1_core::nds::{NdsError, Region, RegionProfile};

use crate::support::{ARM9_RAM, RomBuilder, Scratch, TestResult, read_tree};

fn files() -> impl Iterator<Item = &'static str> {
    NITROFS_TABLES.into_iter().chain(MIND_TABLES)
}

const BONUSES: &[u8; 24] = b"twenty-four bonus bytes.";

fn records(magic: &[u8], stride: usize, filler: u8) -> Vec<u8> {
    let mut table = [magic, &[1, 0, 0, 0]].concat();
    table.resize(table.len() + stride, filler);
    table
}

fn table(name: &str) -> Vec<u8> {
    match name {
        "DamageTbl.bin" => vec![0; 256 * 8],
        "TokugiDataTbl.bin" => vec![1; 256 * 40],
        "ItemTbl.bin" => records(b"ITEM", 92, 12),
        "EnmyKindTbl.bin" => records(b"EKT\0", 136, 0),
        "BtlEnmyPrm.bin" => records(b"BEPT", 88, 11),
        "AbilityTbl.bin" => vec![2; 32 * 99],
        "SkillTbl.bin" => records(b"SKIL", 240, 0),
        "AI_ActionTBL.bin" => vec![1; 256],
        "AI_CorrectTbl.bin" => vec![5; 2_048],
        "AI_IntelTBL.bin" => vec![6; 2_560],
        "AI_PatternTbl.bin" => vec![7; 480],
        "AI_TargetSelectAllyTbl.bin" => vec![8; 1_280],
        "AI_TargetSelectEnemyTbl.bin" => vec![9; 768],
        "AI_TargetSelectItemTbl.bin" => vec![10; 32],
        _ => vec![3; 8],
    }
}

fn rom_with_tables() -> TestResult<RomBuilder> {
    let location = RegionProfile::from_game_code(*b"AJRP")?
        .skill_bonuses
        .ok_or("no bonus table")?;
    let mut builder = RomBuilder::new();
    builder
        .arm9
        .resize(usize::try_from(location.ram_address - ARM9_RAM)?, 0);
    builder.arm9.extend_from_slice(BONUSES);
    for name in files() {
        builder = builder.file(name, &table(name));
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
fn the_directory_holds_the_sixteen_tables_and_their_manifest() -> TestResult {
    let scratch = Scratch::new("tables")?;
    let rom = rom_with_tables()?.build()?;
    let report = write_tables_bytes(&rom, &scratch.join("tables"))?;
    let mut tree = read_tree(&scratch.join("tables"))?;
    let manifest = String::from_utf8(tree.remove(Path::new(MANIFEST)).ok_or("manifest")?)?;
    assert_eq!(tree.len(), 16);
    assert_eq!(tree[Path::new(ARM9_BONUS_TABLE)], BONUSES);
    for name in files() {
        assert_eq!(tree[Path::new(name)], table(name));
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
fn the_manifest_names_the_region_of_the_rom() {
    let report = TablesReport {
        region: Region::Usa,
        rom_sha256: "ab".to_owned(),
        files: Vec::new(),
    };
    let expected = "{\n  \"region\": \"USA\",\n  \"rom_sha256\": \"ab\",\n";
    assert!(report.to_json().starts_with(expected));
}

fn rom_with(name: &str, data: &[u8]) -> TestResult<RomBuilder> {
    let mut builder = rom_with_tables()?;
    for (known, content) in &mut builder.files {
        if known == name {
            *content = data.to_vec();
        }
    }
    Ok(builder)
}

#[test]
fn a_table_that_its_reader_refuses_writes_nothing() -> TestResult {
    for refused in files() {
        let cut = table(refused).split_last().map(|(_, cut)| cut.to_vec());
        for data in [Vec::new(), cut.ok_or("empty")?, vec![0xEE; 7]] {
            let scratch = Scratch::new("unreadable")?;
            let err = refusal(&rom_with(refused, &data)?, &scratch)?;
            assert!(
                matches!(err, ExtractError::TableUnreadable { name, .. } if name == refused),
                "{refused}: {err}"
            );
            assert!(
                err.to_string()
                    .starts_with(&format!("{refused} of the ROM is unreadable: "))
            );
            assert!(scratch.is_empty()?);
        }
    }
    Ok(())
}

#[test]
fn a_row_that_the_rules_of_a_battle_refuse_writes_nothing() -> TestResult {
    for (refused, row) in [
        ("AI_ActionTBL.bin", 1),
        ("AI_TargetSelectAllyTbl.bin", 5),
        ("AI_TargetSelectEnemyTbl.bin", 3),
    ] {
        let scratch = Scratch::new("unserved")?;
        let mut damaged = table(refused);
        damaged[row * 7] = u8::MAX;
        let err = refusal(&rom_with(refused, &damaged)?, &scratch)?;
        assert!(
            matches!(err, ExtractError::TableUnplayable { name, .. } if name == refused),
            "{refused}: {err}"
        );
        assert!(
            err.to_string()
                .starts_with(&format!("{refused} of the ROM is unusable: row 7 of "))
        );
        assert!(scratch.is_empty()?);
    }
    Ok(())
}

#[test]
fn a_value_outside_the_rules_of_a_team_writes_nothing() -> TestResult {
    for (refused, at) in [("EnmyKindTbl.bin", 8 + 0x0D), ("SkillTbl.bin", 8 + 0xA4)] {
        let scratch = Scratch::new("refused")?;
        let mut damaged = table(refused);
        damaged[at] = 250;
        let err = refusal(&rom_with(refused, &damaged)?, &scratch)?;
        assert!(
            matches!(err, ExtractError::TableRefused { name, .. } if name == refused),
            "{refused}: {err}"
        );
        assert!(
            err.to_string()
                .starts_with(&format!("{refused} of the ROM is refused: "))
        );
        assert!(scratch.is_empty()?);
    }
    Ok(())
}

#[test]
fn a_damage_table_too_short_for_the_skills_writes_nothing() -> TestResult {
    let scratch = Scratch::new("short")?;
    let err = refusal(&rom_with("DamageTbl.bin", &[0; 8])?, &scratch)?;
    assert!(
        matches!(err, ExtractError::TableUnplayable { name, .. } if name == "DamageTbl.bin"),
        "{err}"
    );
    assert!(scratch.is_empty()?);
    Ok(())
}

#[test]
fn a_table_without_a_record_writes_nothing() -> TestResult {
    for empty in [
        "ItemTbl.bin",
        "EnmyKindTbl.bin",
        "BtlEnmyPrm.bin",
        "SkillTbl.bin",
    ] {
        let scratch = Scratch::new("no-record")?;
        let mut header = table(empty)[..4].to_vec();
        header.extend([0; 4]);
        let err = refusal(&rom_with(empty, &header)?, &scratch)?;
        assert!(
            matches!(err, ExtractError::TableEmpty(name) if name == empty),
            "{err}"
        );
        assert_eq!(err.to_string(), format!("{empty} of the ROM is empty"));
        assert!(scratch.is_empty()?);
    }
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
    for missing in files() {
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

#[test]
fn two_different_tables_of_one_name_write_nothing() -> TestResult {
    for name in files() {
        let mut altered = table(name);
        altered[0] ^= 1;
        for other in [name.to_owned(), name.to_uppercase()] {
            let twice = rom_with_tables()?.file(&other, &altered);
            let scratch = Scratch::new("two-tables")?;
            let err = refusal(&twice, &scratch)?;
            assert!(
                matches!(&err, ExtractError::Conflict(path) if *path == other),
                "{other}: {err}"
            );
            assert!(scratch.is_empty()?);
        }
    }
    Ok(())
}

#[test]
fn the_same_table_twice_is_written_once() -> TestResult {
    let twice = rom_with_tables()?.file("DamageTbl.bin", &table("DamageTbl.bin"));
    let scratch = Scratch::new("same-table")?;
    let report = write_tables_bytes(&twice.build()?, &scratch.join("tables"))?;
    assert_eq!(report.files.len(), 16);
    Ok(())
}
