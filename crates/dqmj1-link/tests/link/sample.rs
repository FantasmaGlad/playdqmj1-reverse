use dqmj1_link::object::elf::{ALLOCATED, NO_BITS, PROGRAM_BITS};

use crate::support::bytes;

const EXECUTABLE: u32 = 4;
const GLOBAL_FUNCTION: u8 = 0x12;
const GLOBAL: u8 = 0x10;
const LOCAL_SECTION: u8 = 3;

pub struct Piece {
    pub name: String,
    pub kind: u32,
    pub flags: u32,
    pub align: u32,
    pub bytes: Vec<u8>,
    pub relocations: Vec<(u32, String, u8)>,
}

pub struct Named {
    pub text: String,
    pub home: u16,
    pub value: u32,
    pub size: u32,
    pub information: u8,
}

#[derive(Default)]
pub struct Sample {
    pub pieces: Vec<Piece>,
    pub names: Vec<Named>,
}

impl Sample {
    pub fn function(mut self, name: &str, words: &[u32], calls: &[(u32, &str, u8)]) -> Self {
        let code = bytes(words);
        self.names.push(Named {
            text: name.to_owned(),
            home: u16::try_from(self.pieces.len() + 1).unwrap_or(0),
            value: 0,
            size: u32::try_from(code.len()).unwrap_or(0),
            information: GLOBAL_FUNCTION,
        });
        self.pieces.push(Piece {
            name: format!(".text.{name}"),
            kind: PROGRAM_BITS,
            flags: ALLOCATED | EXECUTABLE,
            align: 4,
            bytes: code,
            relocations: calls
                .iter()
                .map(|(offset, symbol, kind)| (*offset, (*symbol).to_owned(), *kind))
                .collect(),
        });
        self
    }

    pub fn piece(mut self, name: &str, kind: u32, flags: u32, bytes: Vec<u8>) -> Self {
        self.pieces.push(Piece {
            name: name.to_owned(),
            kind,
            flags,
            align: 4,
            bytes,
            relocations: Vec::new(),
        });
        self
    }

    fn names(&self) -> Vec<(String, u32, u32, u8, u16)> {
        let mut names = vec![(String::new(), 0, 0, 0, 0)];
        names.extend(
            (1..)
                .zip(&self.pieces)
                .map(|(home, piece)| (format!("${}", piece.name), 0, 0, LOCAL_SECTION, home)),
        );
        names.extend(self.names.iter().map(|name| {
            (
                name.text.clone(),
                name.value,
                name.size,
                name.information,
                name.home,
            )
        }));
        for (_, symbol, _) in self.pieces.iter().flat_map(|piece| &piece.relocations) {
            if !names.iter().any(|name| name.0 == *symbol) {
                names.push((symbol.clone(), 0, 0, GLOBAL, 0));
            }
        }
        names
    }

    pub fn build(&self) -> Vec<u8> {
        let names = self.names();
        let mut strings = vec![0];
        let mut table = Vec::new();
        for (name, value, size, information, home) in &names {
            let at = if name.is_empty() { 0 } else { strings.len() };
            if !name.is_empty() {
                strings.extend(name.bytes().chain([0]));
            }
            table.extend(bytes(&[u32::try_from(at).unwrap_or(0), *value, *size]));
            table.extend([*information, 0]);
            table.extend(home.to_le_bytes());
        }
        let count = u32::try_from(self.pieces.len()).unwrap_or(0);
        let mut sections: Vec<(String, [u32; 6], u32, Vec<u8>)> = Vec::new();
        for piece in &self.pieces {
            let size = u32::try_from(piece.bytes.len()).unwrap_or(0);
            let held = if piece.kind == NO_BITS {
                Vec::new()
            } else {
                piece.bytes.clone()
            };
            let fields = [piece.kind, piece.flags, 0, 0, piece.align, 0];
            sections.push((piece.name.clone(), fields, size, held));
        }
        let related: Vec<_> = self
            .pieces
            .iter()
            .filter(|piece| !piece.relocations.is_empty())
            .collect();
        let symbols = count + u32::try_from(related.len()).unwrap_or(0) + 1;
        for (index, piece) in (1..).zip(&self.pieces) {
            let mut entries = Vec::new();
            for (offset, symbol, kind) in &piece.relocations {
                let found = names.iter().position(|name| name.0 == *symbol).unwrap_or(0);
                entries.extend([
                    *offset,
                    u32::try_from(found).unwrap_or(0) << 8 | u32::from(*kind),
                ]);
            }
            if !entries.is_empty() {
                let held = bytes(&entries);
                let size = u32::try_from(held.len()).unwrap_or(0);
                sections.push((
                    format!(".rel{}", piece.name),
                    [9, 0, symbols, index, 4, 8],
                    size,
                    held,
                ));
            }
        }
        let size = |held: &Vec<u8>| u32::try_from(held.len()).unwrap_or(0);
        sections.push((
            ".symtab".to_owned(),
            [2, 0, symbols + 1, count + 1, 4, 16],
            size(&table),
            table,
        ));
        sections.push((
            ".strtab".to_owned(),
            [3, 0, 0, 0, 1, 0],
            size(&strings),
            strings,
        ));
        assemble(sections)
    }
}

fn assemble(mut sections: Vec<(String, [u32; 6], u32, Vec<u8>)>) -> Vec<u8> {
    let mut names = vec![0];
    let mut places = Vec::new();
    sections.push((".shstrtab".to_owned(), [3, 0, 0, 0, 1, 0], 0, Vec::new()));
    for (name, ..) in &sections {
        places.push(u32::try_from(names.len()).unwrap_or(0));
        names.extend(name.bytes().chain([0]));
    }
    if let Some(last) = sections.last_mut() {
        last.2 = u32::try_from(names.len()).unwrap_or(0);
        last.3 = names;
    }
    let mut file = vec![0; 52];
    let mut headers = vec![0; 10];
    for ((_, [kind, flags, link, info, align, entry], size, held), name) in
        sections.iter().zip(places)
    {
        let start = u32::try_from(file.len()).unwrap_or(0);
        headers.extend([
            name, *kind, *flags, 0, start, *size, *link, *info, *align, *entry,
        ]);
        file.extend(held);
        file.resize(file.len().next_multiple_of(4), 0);
    }
    let start = u32::try_from(file.len()).unwrap_or(0);
    file.extend(bytes(&headers));
    let count = u16::try_from(sections.len() + 1).unwrap_or(0);
    file[..7].copy_from_slice(&[0x7F, b'E', b'L', b'F', 1, 1, 1]);
    let mut half = |at: usize, value: u16| file[at..at + 2].copy_from_slice(&value.to_le_bytes());
    for (at, value) in [(0x10, 1), (0x12, 40), (0x14, 1), (0x28, 52), (0x2E, 40)] {
        half(at, value);
    }
    half(0x30, count);
    half(0x32, count - 1);
    file[0x20..0x24].copy_from_slice(&start.to_le_bytes());
    file[0x24..0x28].copy_from_slice(&0x0500_0000_u32.to_le_bytes());
    file
}
