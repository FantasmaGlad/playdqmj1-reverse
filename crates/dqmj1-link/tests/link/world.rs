use std::fs;
use std::path::PathBuf;

use dqmj1_extract::digest::sha256_hex;
use dqmj1_link::LinkError;
use dqmj1_link::actions::run;
use dqmj1_link::cartridge::{Cartridge, Startup};
use dqmj1_link::chart::Chart;
use dqmj1_link::cli::parse;
use dqmj1_link::memory::Memory;
use dqmj1_link::object::{self, ARM_CALL, Objects};
use dqmj1_link::symbols::Symbols;
use dqmj1_map::files::{facts_of, notes_path, with_survey, write_facts};
use dqmj1_map::image::Module;
use playdqmj1_core::nds::Region;

use crate::rom::{
    CLEAR_R0, COMPARE_R0, DTCM, ENTRY, ITCM, LOAD_R0_FROM_R0, NOTHING, OVERLAY, POP, PUSH, RETURN,
    Rom, call, jump_if_equal, literal,
};
use crate::sample::Sample;
use crate::support::{Scratch, TestResult};

pub const FIRST: u32 = OVERLAY;
pub const VALUE: u32 = OVERLAY + 0x10;
pub const NAMER: u32 = OVERLAY + 0x40;
pub const TAIL: u32 = OVERLAY + 0x4C;
pub const DATA: u32 = OVERLAY + 0x5C;
pub const KIT: u32 = ENTRY + 0x20;
pub const TABLE: u32 = ENTRY + 0x28;
pub const FAR_CALL: u32 = ENTRY + 0x0C;

pub fn rom() -> Rom {
    let mut arm9 = vec![0; 0x200];
    arm9.extend([
        PUSH,
        call(ENTRY + 4, ITCM),
        call(ENTRY + 8, KIT),
        call(FAR_CALL, TAIL),
        literal(ENTRY + 0x10, ENTRY + 0x18),
        POP,
        DTCM,
        0,
        CLEAR_R0,
        RETURN,
        NAMER,
        0x1234,
    ]);
    let mut overlay1 = vec![PUSH, call(FIRST + 4, VALUE), call(FIRST + 8, TAIL), POP];
    overlay1.extend([literal(VALUE, NAMER - 4), LOAD_R0_FROM_R0]);
    overlay1.extend([NOTHING; 8]);
    overlay1.extend([RETURN, DATA + 8]);
    overlay1.extend([literal(NAMER, NAMER + 8), RETURN, VALUE]);
    overlay1.extend([COMPARE_R0, jump_if_equal(TAIL + 4, NAMER), CLEAR_R0, RETURN]);
    overlay1.extend([NAMER, FIRST, 7]);
    let other = vec![0, PUSH, POP, OVERLAY + 4];
    let single = (OVERLAY + 12, OVERLAY + 16);
    Rom {
        arm9,
        overlays: [other.clone(), overlay1, other],
        initializers: [single, (DATA, DATA + 8), single],
        itcm: vec![RETURN],
        filler: 0xFF,
        footer: 0xDEC0_0621,
    }
}

pub struct World {
    pub scratch: Scratch,
    pub digest: String,
    pub bytes: Vec<u8>,
}

pub fn notes(module: Module, addresses: &[u32]) -> String {
    let entries = addresses.iter().map(|address| {
        format!(
            "    {{\"address\": \"{address:#010x}\", \"id\": \"note_{address:x}\", \
             \"kind\": \"function\", \"origin\": {{\"value\": \"game\", \"evidence\": \
             \"The test bench compares it with the rules of the game: sample.\"}}, \
             \"summary\": \"A sample.\", \"bench\": \"sample\"}}"
        )
    });
    let entries: Vec<String> = entries.collect();
    let entries = entries.join(",\n");
    format!(
        "{{\n  \"schema\": 1,\n  \"module\": \"{module}\",\n  \"entries\": [\n{entries}\n  ]\n}}\n"
    )
}

pub fn value_of() -> Sample {
    let words = [PUSH, 0xEBFF_FFFE, POP];
    Sample::default().function("value_of", &words, &[(4, "tail", ARM_CALL)])
}

impl World {
    pub fn new(test: &str) -> TestResult<Self> {
        Self::of(test, &rom())
    }

    pub fn of(test: &str, rom: &Rom) -> TestResult<Self> {
        let scratch = Scratch::new(test)?;
        let bytes = rom.build()?;
        let path = scratch.put("game.nds", &bytes)?;
        let map = scratch.join("map");
        let facts = with_survey(&path, Region::Eur, |survey| Ok(facts_of(survey)))?;
        write_facts(&map, &facts)?;
        fs::write(
            notes_path(&map, Module::Arm9),
            notes(Module::Arm9, &[ENTRY, KIT]),
        )?;
        let ours = [FIRST, VALUE, NAMER, TAIL];
        fs::write(
            notes_path(&map, Module::Overlay1),
            notes(Module::Overlay1, &ours),
        )?;
        let world = Self {
            scratch,
            digest: sha256_hex(&bytes),
            bytes,
        };
        for module in ["arm9", "arm9-itcm", "overlay0", "overlay2"] {
            world
                .scratch
                .put(&format!("tree/rom/eur/{module}.sym"), "")?;
        }
        world.symbols(&[
            (FIRST, "first"),
            (VALUE, "value_of"),
            (TAIL, "tail"),
            (DATA, "names"),
        ])?;
        world.object("battle/value", &value_of().build())?;
        Ok(world)
    }

    pub fn symbols(&self, symbols: &[(u32, &str)]) -> TestResult {
        let lines = symbols
            .iter()
            .map(|(address, name)| format!("{name} {address:#010x}\n"));
        self.scratch
            .put("tree/rom/eur/overlay1.sym", lines.collect::<String>())?;
        Ok(())
    }

    pub fn object(&self, name: &str, bytes: &[u8]) -> TestResult {
        self.scratch.put(&format!("tree/{name}.c"), "")?;
        self.scratch.put(&format!("tree/build/{name}.o"), bytes)?;
        Ok(())
    }

    pub fn path(&self, name: &str) -> String {
        self.scratch.join(name).display().to_string()
    }

    pub fn tree(&self) -> PathBuf {
        self.scratch.join("tree")
    }

    pub fn run(&self, words: &[&str]) -> Result<String, LinkError> {
        let words = words.iter().map(|word| match *word {
            "game.nds" | "map" | "tree" | "out.nds" | "again.nds" => self.path(word).into(),
            other => other.into(),
        });
        let command = parse(words).map_err(|err| LinkError::Refused(vec![err.to_string()]))?;
        run(&command, &self.digest)
    }

    pub fn load(&self) -> TestResult<(Startup, Memory)> {
        self.load_from("game.nds")
    }

    pub fn load_from(&self, name: &str) -> TestResult<(Startup, Memory)> {
        let bytes = fs::read(self.scratch.join(name))?;
        let cartridge = Cartridge::open(&self.scratch.join(name), &sha256_hex(&bytes))?;
        Ok(cartridge.load()?)
    }

    pub fn chart(&self, memory: &Memory) -> Result<Chart, LinkError> {
        Chart::open(&self.scratch.join("map"), memory)
    }

    pub fn objects(&self) -> Result<Objects, LinkError> {
        let load = self
            .load()
            .map_err(|err| LinkError::Refused(vec![err.to_string()]))?;
        let chart = self.chart(&load.1)?;
        let symbols = Symbols::open(&self.tree(), &chart)?;
        object::open(&self.tree(), &symbols, &chart)
    }
}
