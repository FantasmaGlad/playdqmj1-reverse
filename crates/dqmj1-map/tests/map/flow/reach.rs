use dqmj1_map::flow::Nature;

use super::first;
use crate::facts::BASE;
use crate::support::TestResult;

const TABLE: &str = "E2400003 E3500002 908FF100 EA000002 EA000001 EA000000 EAFFFFFF E12FFF1E";
const LOST: &str = "E92D4010 EA000000 FFFFFFFF E8BD8010";
const LOST_CODE: &str = "E92D4010 EA000000 E3A00001 E8BD8010";
const LOST_EPILOGUE: &str = "E92D4010 E1A00000 EAFFFFFD E8BD8010";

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
