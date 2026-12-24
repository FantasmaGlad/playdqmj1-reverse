mod copies;
mod declarations;
mod excuses;
mod fields;
mod object;
mod objects;
mod pointers;

use std::collections::BTreeSet;
use std::fs;

use dqmj1_map::MapError;
use dqmj1_map::files::write_reading;
use dqmj1_map::flow::{Answer, Base, Reach, Word};
use dqmj1_map::image::Module;
use dqmj1_map::layout::{Report, compare};

use self::object::{Field, SIGNED, UNSIGNED, Unit, field};
use crate::check::{Sample, place};
use crate::flow::{idle, reach};
use crate::support::{Scratch, TestResult};

const FIRST: u32 = 0x0200_0000;
const SECOND: u32 = FIRST + 8;
const THINGS: u32 = FIRST + 0x10;
const CHOSEN: u32 = FIRST + 0x24;
const SYMBOLS: &str = "choose 0x02000000\nother 0x02000008\nthings 0x02000010\nchosen 0x02000024\n";

struct Tree {
    objects: Vec<Vec<u8>>,
    symbols: String,
    justified: Option<String>,
    first: Vec<Reach>,
    second: Vec<Reach>,
}

impl Tree {
    fn new(objects: Vec<Vec<u8>>, second: Vec<Reach>) -> Self {
        Self {
            objects,
            symbols: SYMBOLS.to_owned(),
            justified: None,
            first: Vec::new(),
            second,
        }
    }

    fn of(second: Vec<Reach>) -> Self {
        Self::new(vec![things(thing_fields, 10)], second)
    }

    fn compare(self, name: &str) -> TestResult<Result<Report, MapError>> {
        let (map, root) = self.install(name)?;
        Ok(compare(map.path(), root.path(), &root.join("debug")))
    }

    fn install(mut self, name: &str) -> TestResult<(Scratch, Scratch)> {
        let mut sample = Sample::new();
        let places = [THINGS, CHOSEN].map(|address| place(Module::Arm9, address));
        for function in &mut sample.first().functions {
            function.reads = places.into();
            function.writes = places.into();
        }
        sample.first().functions[1].calls = vec![place(Module::Arm9, FIRST)];
        let mut reading = idle(&sample.modules);
        let flow = &mut reading.flows[0].functions[0];
        let words = (0..3).map(Word::Register).chain((0..3).map(Word::Stack));
        flow.arguments = words.collect::<BTreeSet<_>>();
        flow.uncertain = vec![(Word::Register(3), "stack slot".to_owned())];
        flow.result_read = Answer::Yes;
        self.first.sort();
        self.second.sort();
        reading.accesses[0].functions[0].accesses = self.first;
        reading.accesses[0].functions[1].accesses = self.second;
        let map = Scratch::new(name)?;
        sample.write(&map)?;
        write_reading(map.path(), &reading)?;
        let root = Scratch::new(&format!("{name}-tree"))?;
        fs::create_dir_all(root.join("debug/deep"))?;
        fs::create_dir_all(root.join("rom/eur"))?;
        for (index, object) in self.objects.iter().enumerate() {
            fs::write(root.join(&format!("debug/deep/{index}.o")), object)?;
        }
        fs::write(root.join("rom/eur/arm9.sym"), &self.symbols)?;
        if let Some(text) = self.justified {
            fs::write(root.join("rom/eur/justified.txt"), text)?;
        }
        Ok((map, root))
    }
}

fn thing_fields(unit: &mut Unit) -> Vec<Field> {
    let half = unit.scalar(2, UNSIGNED);
    let signed = unit.scalar(2, SIGNED);
    let byte = unit.scalar(1, UNSIGNED);
    let bytes = unit.array(byte, 3);
    vec![
        field("count", half, 0),
        field("gain", signed, 2),
        Field {
            bits: Some(4),
            ..field("low", byte, 32)
        },
        field("unknown_5", bytes, 5),
        field("last", half, 8),
    ]
}

fn things(fields: impl Fn(&mut Unit) -> Vec<Field>, size: u8) -> Vec<u8> {
    let mut unit = Unit::new();
    let fields = fields(&mut unit);
    let thing = unit.group("thing", size, &fields);
    let pointer = unit.pointer(thing);
    let array = unit.array(thing, 2);
    unit.variable("things", array);
    unit.variable("chosen", pointer);
    unit.function("choose", pointer, &[pointer]);
    unit.build()
}

fn at(offset: i32, width: u32) -> Reach {
    Reach {
        site: SECOND,
        offset,
        width,
        signed: (width < 4).then_some(false),
        ..reach(Base::Fixed(place(Module::Arm9, THINGS)))
    }
}

fn from(site: u32, base: Base, offset: i32, width: u32) -> Reach {
    Reach {
        site,
        base,
        ..at(offset, width)
    }
}

fn stepped(mut reach: Reach, steps: &[u32]) -> Reach {
    reach.steps = steps.to_vec();
    reach
}

fn signed(reach: Reach) -> Reach {
    Reach {
        signed: Some(true),
        ..reach
    }
}

fn counts(report: &Report) -> [usize; 5] {
    let total = report.total();
    let refused = report.refused.len();
    [
        total.fitting,
        total.unnamed,
        total.unfollowed,
        report.untyped_count(),
        refused,
    ]
}
