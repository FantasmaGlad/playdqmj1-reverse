use std::path::PathBuf;

use dqmj1_link::actions::run;
use dqmj1_link::cartridge::EUROPEAN_ROM;
use dqmj1_link::cli::parse;

use crate::support::{Scratch, TestResult};

fn rom() -> TestResult<PathBuf> {
    let path = std::env::var_os("PLAYDQMJ1_ROM_EUR").ok_or("PLAYDQMJ1_ROM_EUR is not set")?;
    Ok(PathBuf::from(path))
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn the_european_rom_is_built_again() -> TestResult {
    let scratch = Scratch::new("european")?;
    let words = [
        "original".into(),
        rom()?.into(),
        scratch.join("out.nds").into(),
    ];
    let report = run(&parse(words)?, EUROPEAN_ROM)?;
    assert!(
        report.contains(&format!("built={EUROPEAN_ROM}\n")),
        "{report}"
    );
    Ok(())
}
