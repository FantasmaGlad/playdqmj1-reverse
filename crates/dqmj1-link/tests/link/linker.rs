use dqmj1_link::linker::{Absolute, Absolutes, checked, require_version, told};
use dqmj1_link::object::elf::{Elf, Kind};
use dqmj1_link::place::Placed;
use dqmj1_map::image::Module;

use crate::rom::{NOTHING, call, jump};
use crate::support::{TestResult, refusal, refuses};
use crate::world::{TAIL, VALUE, World};

const AT: u32 = VALUE + 4;

fn linked() -> TestResult<(World, Vec<Placed>, Absolutes, Elf)> {
    let world = World::new(&format!("linked-{:?}", std::thread::current().id()))?;
    let placed = vec![Placed {
        object: 0,
        section: 1,
        module: Module::Overlay1,
        address: AT,
    }];
    let tail = Absolute {
        pointer: TAIL,
        is_function: true,
    };
    let absolutes = Absolutes::from([("tail".to_owned(), tail)]);
    let mut program = world.objects()?.all()[0].elf.clone();
    program.kind = Kind::Executable;
    program.sections.truncate(2);
    let section = &mut program.sections[1];
    ".placed0".clone_into(&mut section.name);
    section.address = AT;
    section.bytes[4..8].copy_from_slice(&call(AT + 4, TAIL).to_le_bytes());
    Ok((world, placed, absolutes, program))
}

#[test]
fn a_program_that_the_linker_changed_is_refused() -> TestResult {
    let (world, placed, absolutes, program) = linked()?;
    let objects = world.objects()?;
    let check = |program: &Elf| checked(program, objects.all(), &placed, &absolutes);
    assert_eq!(check(&program)?, [program.sections[1].bytes.clone()]);
    let mut other = program.clone();
    other.sections[1].address += 4;
    refuses(check(&other), "the linker changed it")?;
    let mut other = program.clone();
    other.sections[1].bytes[0] ^= 1;
    refuses(check(&other), "the linker changed it")?;
    let mut other = program.clone();
    other.sections[1].size += 4;
    refuses(check(&other), "the linker changed it")?;
    let mut other = program.clone();
    ".placed1".clone_into(&mut other.sections[1].name);
    refuses(check(&other), "lost the section .placed0")?;
    let mut other = program.clone();
    let mut stub = other.sections[1].clone();
    ".stubs".clone_into(&mut stub.name);
    other.sections.push(stub);
    refuses(check(&other), "added the section .stubs")?;
    for word in [
        call(AT + 4, TAIL + 4),
        jump(AT + 4, TAIL),
        NOTHING,
        call(AT + 4, TAIL) & 0x1FFF_FFFF,
    ] {
        let mut other = program.clone();
        other.sections[1].bytes[4..8].copy_from_slice(&word.to_le_bytes());
        assert!(
            refusal(check(&other))?.contains("+0x4: the linker aims elsewhere"),
            "{word:#x}"
        );
    }
    let unknown = checked(&program, objects.all(), &placed, &Absolutes::new());
    refuses(unknown, "the linker aims elsewhere")?;
    Ok(())
}

#[test]
fn another_version_of_the_tools_is_refused() -> TestResult {
    require_version("ld", "GNU ld (2.47-6ubuntu1+33) 2.47\nCopyright")?;
    for answer in ["GNU ld (2.47-6ubuntu1+33) 2.46", "GNU ld 2.47.1", ""] {
        refuses(require_version("ld", answer), "version 2.47 is expected")?;
    }
    Ok(())
}

#[test]
fn a_warning_of_the_tools_is_refused() -> TestResult {
    assert_eq!(told("ld", true, b"fine\n", b"")?, "fine");
    refuses(
        told("ld", true, b"", b"ld: warning: odd"),
        "ld: warning: odd",
    )?;
    refuses(told("ld", false, b"", b""), "ld: it failed")
}
