use dqmj1_map::compare::{Cause, compare, read_functions};
use dqmj1_map::survey::survey_rom;
use playdqmj1_core::nds::Rom;

use crate::builder::RomSample;
use crate::support::{TestResult, refusal};

const SAME: &str = "\
arm9 0x02000800 16 arm
arm9-itcm 0x01ff8000 4 arm
overlay0 0x02100000 8 arm
overlay1 0x02100000 8 arm
overlay2 0x02100000 8 arm
arm7 0x02380000 12 arm
arm7-wram 0x037f8000 4 arm
";

fn causes(text: &str) -> TestResult<Vec<(Cause, u32)>> {
    let rom = RomSample::new().build()?;
    let survey = survey_rom(&Rom::parse(&rom)?)?;
    let found = compare(&survey, &read_functions(&[text.to_owned()])?);
    let differences = found.into_iter().filter(|found| found.cause != Cause::Same);
    Ok(differences
        .map(|found| (found.cause, found.address))
        .collect())
}

#[test]
fn each_difference_has_its_cause() -> TestResult {
    let itcm = "arm9-itcm 0x01ff8000 4 arm\n";
    let entry = "arm9 0x02000800 16 arm";
    let cases = [
        (SAME.to_owned(), None),
        (
            SAME.replace(itcm, ""),
            Some((Cause::Unreached, 0x01FF_8000)),
        ),
        (
            SAME.replace(entry, "arm9 0x02000800 8 arm"),
            Some((Cause::EndsEarlier, 0x0200_0800)),
        ),
        (
            SAME.replace(entry, "arm9 0x02000800 20 arm"),
            Some((Cause::EndsLater, 0x0200_0800)),
        ),
        (
            SAME.replace(entry, "arm9 0x02000800 16 thumb"),
            Some((Cause::OtherMode, 0x0200_0800)),
        ),
        (
            format!("{SAME}arm9 0x02000804 4 arm\n"),
            Some((Cause::JumpTarget, 0x0200_0804)),
        ),
        (
            format!("{SAME}overlay1 0x02100008 4 arm\n"),
            Some((Cause::InData, 0x0210_0008)),
        ),
    ];
    let split = SAME.replace(entry, "arm9 0x02000800 8 arm\narm9 0x02000808 8 arm");
    let expected = [
        (Cause::Split, 0x0200_0800),
        (Cause::JumpTarget, 0x0200_0808),
    ];
    assert_eq!(causes(&split)?, expected);
    for (text, expected) in cases {
        assert_eq!(causes(&text)?, Vec::from_iter(expected), "{text}");
    }
    Ok(())
}

#[test]
fn a_line_that_is_no_function_is_refused() -> TestResult {
    for line in [
        "arm9 0x02000800 16",
        "arm9 02000800 16 arm",
        "arm8 0x02000800 16 arm",
        "arm9 0x02000800 -1 arm",
        "arm9 0x02000800 16 mips",
        "arm9 0xffffffff 16 arm",
    ] {
        let reason = refusal(read_functions(&[line.to_owned()]))?;
        assert!(reason.contains("not a function"), "{reason}");
    }
    Ok(())
}
