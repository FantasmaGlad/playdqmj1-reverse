use std::collections::BTreeMap;
use std::fmt::Write as _;
use std::path::Path;
use std::process::Command;

use dqmj1_extract::rom::read_at_most;
use dqmj1_map::decode::{Flow, Mode, decode};

use crate::LinkError;
use crate::branch::retarget;
use crate::object::elf::{self, Binding, Elf, Home, Kind, Relocation, Section};
use crate::object::{
    ABSOLUTE_WORD, ARM_CALL, ARM_JUMP, EXCHANGE_MARK, Object, THUMB_CALL, is_loaded,
};
use crate::output::Workshop;
use crate::place::Placed;

const ASSEMBLER: &str = "arm-none-eabi-as";
const LINKER: &str = "arm-none-eabi-ld";
const VERSION: &str = "2.47";
const SHOWN_BYTES: usize = 6_000;
const MAX_LINKED_BYTES: u64 = 64 * 1024 * 1024;
const PLACED: &str = ".placed";
const STUBS: &str = "*(.glue_7) *(.glue_7t) *(.vfp11_veneer) *(.v4_bx) *(.iplt) *(.rel.iplt) \
                     *(.igot.plt) *(.rel.dyn)";
const LEFT_OUT: &str = "*(.text) *(.data) *(.bss) *(.comment) *(.ARM.attributes) \
                        *(.note.GNU-stack) *(.debug*)";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Absolute {
    pub pointer: u32,
    pub is_function: bool,
}

pub type Absolutes = BTreeMap<String, Absolute>;

fn run(workshop: &Workshop, program: &str, arguments: &[String]) -> Result<String, LinkError> {
    let failed = |reason: String| LinkError::Tool {
        program: program.to_owned(),
        reason,
    };
    let output = Command::new(program)
        .args(arguments)
        .current_dir(workshop.path())
        .env("LC_ALL", "C")
        .output()
        .map_err(|cause| failed(cause.to_string()))?;
    told(
        program,
        output.status.success(),
        &output.stdout,
        &output.stderr,
    )
}

pub fn told(program: &str, succeeded: bool, out: &[u8], err: &[u8]) -> Result<String, LinkError> {
    let shown = |bytes: &[u8]| {
        let bytes = bytes.get(..SHOWN_BYTES).unwrap_or(bytes);
        String::from_utf8_lossy(bytes).trim().to_owned()
    };
    if succeeded && err.is_empty() {
        return Ok(shown(out));
    }
    let reason = if succeeded { "it warned" } else { "it failed" };
    Err(LinkError::Tool {
        program: program.to_owned(),
        reason: format!("{reason}\n{}", shown(err)),
    })
}

pub fn require_version(program: &str, answer: &str) -> Result<(), LinkError> {
    let first = answer.lines().next().unwrap_or_default();
    if first.split(' ').next_back() == Some(VERSION) {
        return Ok(());
    }
    Err(LinkError::Tool {
        program: program.to_owned(),
        reason: format!("version {VERSION} is expected, this one says {first:?}"),
    })
}

fn assembly(absolutes: &Absolutes) -> String {
    let mut text = String::from(".syntax unified\n");
    for (name, absolute) in absolutes {
        let _ = writeln!(text, ".global {name}");
        if absolute.is_function {
            let _ = writeln!(text, ".type {name}, %function");
        }
        let _ = writeln!(text, ".set {name}, {:#010x}", absolute.pointer);
    }
    text
}

fn script(objects: &[Object], placed: &[Placed]) -> String {
    let mut text = String::from("SECTIONS\n{\n");
    for (index, piece) in placed.iter().enumerate() {
        let section = objects
            .get(piece.object)
            .and_then(|object| object.elf.sections.get(piece.section));
        let name = section.map_or("", |section| &section.name);
        let (address, object) = (piece.address, piece.object);
        let _ = writeln!(
            text,
            "\t{PLACED}{index} {address:#010x} : {{ o{object}.o({name}) }}"
        );
    }
    let _ = writeln!(
        text,
        "\t.stubs : {{ {STUBS} }}\n\t/DISCARD/ : {{ {LEFT_OUT} }}\n}}"
    );
    text
}

pub fn link(
    workshop: &Workshop,
    objects: &[Object],
    placed: &[Placed],
    absolutes: &Absolutes,
) -> Result<Vec<Vec<u8>>, LinkError> {
    for program in [ASSEMBLER, LINKER] {
        require_version(program, &run(workshop, program, &["--version".to_owned()])?)?;
    }
    for (index, object) in objects.iter().enumerate() {
        workshop.write(&format!("o{index}.o"), &object.bytes)?;
    }
    workshop.write("rom.s", assembly(absolutes).as_bytes())?;
    let arguments = ["-mcpu=arm946e-s", "rom.s", "-o", "rom.o"];
    run(workshop, ASSEMBLER, &arguments.map(str::to_owned))?;
    workshop.write("link.ld", script(objects, placed).as_bytes())?;
    let options = [
        "-T",
        "link.ld",
        "--nmagic",
        "--no-check-sections",
        "--no-warn-rwx-segments",
        "--orphan-handling=error",
        "--fatal-warnings",
        "-e",
        "0",
        "-o",
        "linked.elf",
        "rom.o",
    ];
    let files = (0..objects.len()).map(|index| format!("o{index}.o"));
    let arguments: Vec<String> = options
        .into_iter()
        .map(str::to_owned)
        .chain(files)
        .collect();
    run(workshop, LINKER, &arguments)?;
    let program = read_program(&workshop.path().join("linked.elf"))?;
    checked(&program, objects, placed, absolutes)
}

fn read_program(path: &Path) -> Result<Elf, LinkError> {
    let file = std::fs::File::open(path).map_err(LinkError::at(path))?;
    let size = file.metadata().map_err(LinkError::at(path))?.len();
    let bytes = read_at_most(file, size, MAX_LINKED_BYTES).map_err(LinkError::at(path))?;
    let bytes = bytes.ok_or_else(|| LinkError::refused("the linked program is too large"))?;
    let read = elf::read(&bytes)
        .ok()
        .filter(|elf| elf.kind == Kind::Executable);
    read.ok_or_else(|| LinkError::refused("the linked program is not readable"))
}

pub fn checked(
    program: &Elf,
    objects: &[Object],
    placed: &[Placed],
    absolutes: &Absolutes,
) -> Result<Vec<Vec<u8>>, LinkError> {
    let mut found: BTreeMap<&str, &Section> = BTreeMap::new();
    for section in program.sections.iter().filter(|section| is_loaded(section)) {
        found.insert(&section.name, section);
    }
    let pointers = Pointers {
        objects,
        placed,
        absolutes,
    };
    let mut pieces = Vec::with_capacity(placed.len());
    for (index, piece) in placed.iter().enumerate() {
        let name = format!("{PLACED}{index}");
        let linked = found.remove(name.as_str());
        let missing = || LinkError::refused(format!("the linker lost the section {name}"));
        pointers.check(piece, linked.ok_or_else(missing)?)?;
        pieces.extend(linked.map(|linked| linked.bytes.clone()));
    }
    if let Some(name) = found.keys().next() {
        let reason = format!("the linker added the section {name}");
        return Err(LinkError::refused(reason));
    }
    Ok(pieces)
}

pub fn aim_elsewhere(
    objects: &[Object],
    placed: &[Placed],
    pieces: &mut [Vec<u8>],
    aims: &BTreeMap<&str, u32>,
) -> Result<(), LinkError> {
    for (piece, linked) in placed.iter().zip(pieces) {
        let object = objects.get(piece.object);
        let source = object.and_then(|object| object.elf.sections.get(piece.section));
        let (Some(object), Some(source)) = (object, source) else {
            return Err(LinkError::refused("a placed section has no object"));
        };
        for relocation in &source.relocations {
            let symbol = object.elf.symbols.get(relocation.symbol);
            let named = symbol.filter(|symbol| symbol.binding != Binding::Local);
            let Some(aim) = named.and_then(|symbol| aims.get(symbol.name.as_str())) else {
                continue;
            };
            let (path, name, offset) = (&object.path, &source.name, relocation.offset);
            let lost =
                || LinkError::refused(format!("{path}.o {name}+{offset:#x} is out of reach"));
            let start = offset as usize;
            let word = |bytes: &[u8]| {
                let field = bytes.get(start..)?.first_chunk()?;
                Some(u32::from_le_bytes(*field))
            };
            let new = match relocation.kind {
                ABSOLUTE_WORD => word(&source.bytes).map(|old| old.wrapping_add(*aim)),
                ARM_CALL | ARM_JUMP => word(linked)
                    .and_then(|old| retarget(old, piece.address.wrapping_add(offset), *aim)),
                _ => None,
            };
            let field = linked.get_mut(start..start + 4).ok_or_else(lost)?;
            field.copy_from_slice(&new.ok_or_else(lost)?.to_le_bytes());
        }
    }
    Ok(())
}

fn same_beside_relocations(source: &Section, linked: &[u8]) -> bool {
    let mut free = vec![false; source.bytes.len()];
    for relocation in source
        .relocations
        .iter()
        .filter(|found| found.kind != EXCHANGE_MARK)
    {
        let start = relocation.offset as usize;
        if let Some(field) = free.get_mut(start..start + 4) {
            field.fill(true);
        }
    }
    let pairs = source.bytes.iter().zip(linked).zip(free);
    source.bytes.len() == linked.len()
        && pairs
            .into_iter()
            .all(|((old, new), free)| free || old == new)
}

struct Pointers<'a> {
    objects: &'a [Object],
    placed: &'a [Placed],
    absolutes: &'a Absolutes,
}

impl Pointers<'_> {
    fn check(&self, piece: &Placed, linked: &Section) -> Result<(), LinkError> {
        let object = self.objects.get(piece.object);
        let source = object.and_then(|object| object.elf.sections.get(piece.section));
        let (Some(object), Some(source)) = (object, source) else {
            return Err(LinkError::refused("a placed section has no object"));
        };
        let owner = format!("{}.o {}", object.path, source.name);
        let kept = linked.address == piece.address
            && linked.kind == elf::PROGRAM_BITS
            && linked.size == source.size
            && same_beside_relocations(source, &linked.bytes);
        if !kept {
            let reason = format!("{owner}: the linker changed it");
            return Err(LinkError::refused(reason));
        }
        for relocation in &source.relocations {
            let pointer = self.of(piece.object, relocation.symbol);
            let right = pointer.is_some_and(|pointer| {
                aims(source, &linked.bytes, piece.address, *relocation, pointer)
            });
            if !right {
                let offset = relocation.offset;
                let reason = format!("{owner}+{offset:#x}: the linker aims elsewhere");
                return Err(LinkError::refused(reason));
            }
        }
        Ok(())
    }

    fn of(&self, object: usize, symbol: usize) -> Option<u32> {
        let symbol = self.objects.get(object)?.elf.symbols.get(symbol)?;
        match symbol.home {
            Home::Section(section) => self.placed(object, section, symbol.value),
            _ => self.named(&symbol.name),
        }
    }

    fn named(&self, name: &str) -> Option<u32> {
        if let Some(absolute) = self.absolutes.get(name) {
            return Some(absolute.pointer);
        }
        let mut exports =
            self.objects.iter().enumerate().flat_map(|(index, object)| {
                object.exports.iter().map(move |export| (index, export))
            });
        let (object, export) = exports.find(|(_, export)| export.name == name)?;
        self.placed(object, export.section, export.value)
    }

    fn placed(&self, object: usize, section: usize, value: u32) -> Option<u32> {
        let mut placed = self.placed.iter();
        let piece = placed.find(|piece| piece.object == object && piece.section == section)?;
        piece.address.checked_add(value)
    }
}

fn aims(source: &Section, linked: &[u8], base: u32, relocation: Relocation, pointer: u32) -> bool {
    let start = relocation.offset as usize;
    let word = |bytes: &[u8]| {
        let field = bytes.get(start..)?.first_chunk()?;
        Some(u32::from_le_bytes(*field))
    };
    let (Some(old), Some(new)) = (word(&source.bytes), word(linked)) else {
        return false;
    };
    let at = base.wrapping_add(relocation.offset);
    let (target, mode) = Mode::of_pointer(pointer);
    let decoded = |mode: Mode| {
        let field = linked.get(start..).unwrap_or_default();
        decode(mode, field, at)
    };
    match relocation.kind {
        ABSOLUTE_WORD => new == pointer.wrapping_add(old),
        EXCHANGE_MARK => new == old,
        ARM_CALL | ARM_JUMP if old & 0x00FF_FFFF == 0x00FF_FFFE => {
            let same_condition = old >> 28 == new >> 28 || mode == Mode::Thumb;
            let aimed = match decoded(Mode::Arm).flow {
                Flow::Call { target, mode } => Some((target, mode)),
                Flow::Jump { target } => Some((target, Mode::Arm)),
                _ => None,
            };
            let links = old & 0x0100_0000 == new & 0x0100_0000 || mode == Mode::Thumb;
            same_condition && links && aimed == Some((target, mode))
        }
        THUMB_CALL => decoded(Mode::Thumb).flow == Flow::Call { target, mode },
        _ => false,
    }
}
