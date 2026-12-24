use std::fs;
use std::path::{Path, PathBuf};

use dqmj1_map::check::{check, check_against, check_reading_against};
use dqmj1_map::facts::Facts;
use dqmj1_map::files::{
    accesses_path, facts_of, facts_path, flow_path, with_survey, write_facts, write_reading,
};
use dqmj1_map::flow::{MODULES, read};
use dqmj1_map::image::Module;
use playdqmj1_core::nds::Region;

use crate::support::{Scratch, TestResult, repository_map};

const LINKED_BRANCH: u32 = 0xEB;

fn rom() -> TestResult<PathBuf> {
    let path = std::env::var_os("PLAYDQMJ1_ROM_EUR").ok_or("PLAYDQMJ1_ROM_EUR is not set")?;
    Ok(PathBuf::from(path))
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn the_published_map_comes_from_the_rom() -> TestResult {
    let (facts, reading) = with_survey(&rom()?, Region::Eur, |survey| {
        Ok((facts_of(survey), read(survey)))
    })?;
    check_against(&repository_map(), facts, false)?;
    check_reading_against(&repository_map(), &reading)?;
    Ok(())
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn two_runs_in_two_directories_write_the_same_bytes() -> TestResult {
    let (first, second) = (Scratch::new("first")?, Scratch::new("second")?);
    for scratch in [&first, &second] {
        let map = scratch.join("map");
        let (facts, reading) = with_survey(&rom()?, Region::Eur, |survey| {
            Ok((facts_of(survey), read(survey)))
        })?;
        write_facts(&map, &facts)?;
        write_reading(&map, &reading)?;
        check(&map)?;
    }
    let same = |path: fn(&Path, Module) -> PathBuf, module| -> TestResult {
        let read = |scratch: &Scratch| fs::read(path(&scratch.join("map"), module));
        assert_eq!(read(&first)?, read(&second)?, "{module}");
        Ok(())
    };
    for module in Module::ALL {
        same(facts_path, module)?;
    }
    for module in MODULES {
        same(flow_path, module)?;
        same(accesses_path, module)?;
    }
    Ok(())
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn every_linked_branch_of_a_function_aims_at_a_function() -> TestResult {
    let lost = with_survey(&rom()?, Region::Eur, |survey| {
        let facts = facts_of(survey);
        let mut lost = Vec::new();
        for territory in &survey.territories {
            let image = &territory.image;
            let code = |address| territory.function_over(address).is_some();
            for (address, word) in image.words(image.address, image.end()) {
                let offset = (word << 8).cast_signed() >> 6;
                let target = address.wrapping_add(8).wrapping_add_signed(offset);
                let own = image.holds(target);
                if word >> 24 == LINKED_BRANCH
                    && own
                    && code(address)
                    && !starts(&facts, image.module, target)
                {
                    lost.push((image.module, address, target));
                }
            }
        }
        Ok(lost)
    })?;
    assert_eq!(lost, []);
    Ok(())
}

fn starts(facts: &[Facts], module: Module, address: u32) -> bool {
    let mut functions = facts
        .iter()
        .filter(|facts| facts.module == module)
        .flat_map(|facts| &facts.functions);
    functions.any(|function| function.span.address == address)
}
