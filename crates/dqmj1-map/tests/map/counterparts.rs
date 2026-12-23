use dqmj1_map::check::{check, check_against};
use dqmj1_map::facts::{Counterpart, FunctionFacts};

use crate::check::{Sample, expect, refused};
use crate::support::{Scratch, TestResult, refusal};

fn with_counterparts(change: impl FnOnce(&mut [FunctionFacts])) -> impl FnOnce(&mut Sample) {
    move |map| {
        let functions = &mut map.first().functions;
        for (function, digit) in functions.iter_mut().zip(["a", "b"]) {
            function.signature = digit.repeat(64);
            let counterpart = Counterpart {
                address: function.span.address,
                size: 8,
                signature: function.signature.clone(),
            };
            function.regions.insert("jpn".to_owned(), counterpart);
        }
        change(functions);
    }
}

fn jpn(function: &mut FunctionFacts) -> &mut Counterpart {
    function
        .regions
        .entry("jpn".to_owned())
        .or_insert(Counterpart {
            address: 0,
            size: 0,
            signature: String::new(),
        })
}

#[test]
fn a_counterpart_is_the_same_function() -> TestResult {
    let scratch = Scratch::new("counterparts")?;
    let mut sample = Sample::new();
    with_counterparts(|_| {})(&mut sample);
    sample.write(&scratch)?;
    check(scratch.path())?;
    let mut alone = sample.modules.clone();
    for function in &mut alone[0].functions {
        function.regions.clear();
    }
    check_against(scratch.path(), alone.clone(), false)?;
    let reason = refusal(check_against(scratch.path(), alone, true))?;
    assert!(reason.contains("differs from the ROM"), "{reason}");
    Ok(())
}

#[test]
fn a_counterpart_that_differs_or_is_shared_is_refused() {
    let another = "0x02000000: its jpn counterpart is another function";
    expect(
        refused(
            "counterpart-signature",
            with_counterparts(|functions| {
                jpn(&mut functions[0]).signature = "c".repeat(64);
            }),
        ),
        another,
    );
    expect(
        refused(
            "counterpart-size",
            with_counterparts(|functions| jpn(&mut functions[0]).size = 12),
        ),
        another,
    );
    expect(
        refused(
            "counterpart-odd",
            with_counterparts(|functions| {
                jpn(&mut functions[0]).address = 0x0200_0001;
            }),
        ),
        "jpn 0x02000001 is not aligned",
    );
    expect(
        refused(
            "counterpart-twice",
            with_counterparts(|functions| {
                jpn(&mut functions[1]).address = 0x0200_0000;
            }),
        ),
        "jpn 0x02000000 is already the counterpart of 0x02000000",
    );
    expect(
        refused(
            "counterpart-shared",
            with_counterparts(|functions| {
                functions[1].signature = "a".repeat(64);
                functions[1].regions.clear();
            }),
        ),
        "it has a jpn counterpart and shares its signature",
    );
}
