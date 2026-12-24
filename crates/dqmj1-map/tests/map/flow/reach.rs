use dqmj1_map::flow::Nature;

use super::first;
use crate::facts::BASE;
use crate::support::TestResult;

const TABLE: &str = "E2400003 E3500002 908FF100 EA000002 EA000001 EA000000 EAFFFFFF E12FFF1E";
const LOST: &str = "E92D4010 EA000000 FFFFFFFF E8BD8010";
const LOST_CODE: &str = "E92D4010 EA000000 E3A00001 E8BD8010";
const LOST_EPILOGUE: &str = "E92D4010 E1A00000 EAFFFFFD E8BD8010";
const COPIED_TABLE: &str =
    "E2401003 E1A02001 E3520001 908FF102 EA000001 EA000000 EAFFFFFF E12FFF1E";
const NAMED_TABLE: &str = "E28F1004 E7910100 EA000001 FFFFFFFF FFFFFFFF E12FFF1E";

#[test]
fn a_table_has_its_cases_and_the_value_of_the_first() -> TestResult {
    let flow = first(TABLE)?;
    let found: Vec<_> = flow.jumps.iter().collect();
    let [table] = found.as_slice() else {
        return Err(format!("{found:?}").into());
    };
    assert_eq!((table.address, table.first), (BASE + 8, BASE + 16));
    assert_eq!((table.cases, table.lowest), (3, 3));
    assert_eq!(flow.unreached, []);
    Ok(())
}

#[test]
fn the_selector_of_a_table_may_be_a_copy() -> TestResult {
    let jumps = first(COPIED_TABLE)?.jumps;
    let found: Vec<_> = jumps
        .iter()
        .map(|table| (table.cases, table.lowest))
        .collect();
    assert_eq!(found, [(2, 3)]);
    Ok(())
}

#[test]
fn bytes_that_no_path_reaches_are_named() -> TestResult {
    let cases = [
        (LOST_EPILOGUE, 12, Nature::Epilogue),
        (LOST, 8, Nature::Unknown),
        (LOST_CODE, 8, Nature::Code),
    ];
    for (code, offset, nature) in cases {
        let unreached = first(code)?.unreached;
        let found: Vec<_> = unreached
            .iter()
            .map(|island| (island.address - BASE, island.size, island.nature))
            .collect();
        assert_eq!(found, [(offset, 4, nature)]);
    }
    Ok(())
}

#[test]
fn a_table_read_by_its_address_is_named() -> TestResult {
    let unreached = first(NAMED_TABLE)?.unreached;
    let found: Vec<_> = unreached
        .iter()
        .map(|island| (island.size, island.nature))
        .collect();
    assert_eq!(found, [(8, Nature::Table)]);
    Ok(())
}
