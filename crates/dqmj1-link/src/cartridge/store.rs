use std::collections::BTreeMap;
use std::io::{self, Read, Seek, SeekFrom, Write};

use playdqmj1_core::nds::digest::RomHasher;
use playdqmj1_core::nds::nds_crc16;

use super::{CHUNK_BYTES, Cartridge, Content, Part, hexadecimal, positions};
use crate::LinkError;
use crate::output::Staged;

const FILLER: u8 = 0xFF;
const HEADER_SUM: usize = 0x15E;
const PROGRAM_SIZE: usize = 0x2C;
const USED_SIZE: usize = 0x80;

#[derive(Debug, Default)]
pub struct Changes {
    program: Option<(Vec<u8>, u32)>,
    files: BTreeMap<usize, Vec<u8>>,
}

impl Changes {
    pub fn of_program(bytes: Vec<u8>, size: u32) -> Self {
        Self {
            program: Some((bytes, size)),
            files: BTreeMap::new(),
        }
    }

    pub fn replace_file(&mut self, id: usize, bytes: Vec<u8>) {
        self.files.insert(id, bytes);
    }

    fn of(&self, content: Content) -> Option<&[u8]> {
        match content {
            Content::Program => self.program.as_ref().map(|(bytes, _)| bytes.as_slice()),
            Content::File(id) => self.files.get(&id).map(Vec::as_slice),
            _ => None,
        }
    }

    fn size(&self, part: &Part) -> u32 {
        let changed = self.of(part.content);
        changed.map_or(part.size, |bytes| {
            u32::try_from(bytes.len()).unwrap_or(u32::MAX)
        })
    }
}

struct Sink<'a> {
    out: &'a mut dyn Write,
    hasher: RomHasher,
    written: u64,
}

impl Sink<'_> {
    fn put(&mut self, bytes: &[u8]) -> io::Result<()> {
        self.hasher.update(bytes);
        self.written += bytes.len() as u64;
        self.out.write_all(bytes)
    }

    fn fill(&mut self, until: u32) -> io::Result<()> {
        let filler = vec![FILLER; CHUNK_BYTES];
        while self.written < u64::from(until) {
            let missing = usize::try_from(u64::from(until) - self.written).unwrap_or(usize::MAX);
            self.put(filler.get(..missing).unwrap_or(&filler))?;
        }
        Ok(())
    }
}

impl Cartridge {
    pub fn store(&self, changes: &Changes, staged: &mut Staged) -> Result<String, LinkError> {
        let positions = positions(&self.parts, |part| changes.size(part))?;
        let last = self.parts.last().zip(positions.last());
        let used = last.map_or(0, |(part, start)| start.saturating_add(changes.size(part)));
        if used > self.size {
            let reason = format!("{used} bytes do not fit in a cartridge of {}", self.size);
            return Err(LinkError::refused(reason));
        }
        let header = self.header(changes, &positions, used)?;
        let path = staged.path().to_path_buf();
        let mut sink = Sink {
            out: staged,
            hasher: RomHasher::new(),
            written: 0,
        };
        for (part, start) in self.parts.iter().zip(&positions) {
            sink.fill(*start).map_err(LinkError::at(&path))?;
            let allocations;
            let bytes = match part.content {
                Content::Header => Some(header.as_slice()),
                Content::Allocations => {
                    allocations = self.allocations(changes, &positions);
                    Some(allocations.as_slice())
                }
                content => changes.of(content),
            };
            match bytes {
                Some(bytes) => sink.put(bytes).map_err(LinkError::at(&path))?,
                None => self.copy(part, &mut sink, &path)?,
            }
        }
        sink.fill(self.size).map_err(LinkError::at(&path))?;
        if self.source().digest()? != self.digest {
            return Err(LinkError::refused("the ROM changed while it was read"));
        }
        Ok(hexadecimal(&sink.hasher.finalize()))
    }

    fn copy(
        &self,
        part: &Part,
        sink: &mut Sink<'_>,
        out: &std::path::Path,
    ) -> Result<(), LinkError> {
        let mut file = &self.file;
        let mut left = part.size as usize;
        let mut chunk = vec![0; CHUNK_BYTES.min(left)];
        file.seek(SeekFrom::Start(part.start.into()))
            .map_err(LinkError::at(&self.path))?;
        while left > 0 {
            let piece = chunk.get_mut(..left.min(CHUNK_BYTES)).unwrap_or_default();
            file.read_exact(piece).map_err(LinkError::at(&self.path))?;
            sink.put(piece).map_err(LinkError::at(out))?;
            left -= piece.len();
        }
        Ok(())
    }

    fn header(&self, changes: &Changes, starts: &[u32], used: u32) -> Result<Vec<u8>, LinkError> {
        let size = self.index.header().header_size;
        let mut header = self.source().read(0, size)?;
        let program = self.index.header().arm9.size;
        let program = changes.program.as_ref().map_or(program, |(_, size)| *size);
        let mut fields = vec![(PROGRAM_SIZE, program), (USED_SIZE, used)];
        for (part, start) in self.parts.iter().zip(starts) {
            let field = match part.content {
                Content::Program => 0x20,
                Content::Arm7 => 0x30,
                Content::Names => 0x40,
                Content::Allocations => 0x48,
                Content::Overlays => 0x50,
                Content::Banner => 0x68,
                Content::Header | Content::File(_) => continue,
            };
            fields.push((field, *start));
        }
        for (field, value) in fields {
            let place = header.get_mut(field..field + 4);
            let place = place.ok_or_else(|| LinkError::refused("the header is too short"))?;
            place.copy_from_slice(&value.to_le_bytes());
        }
        let sum = nds_crc16(header.get(..HEADER_SUM).unwrap_or_default());
        if let Some(place) = header.get_mut(HEADER_SUM..HEADER_SUM + 2) {
            place.copy_from_slice(&sum.to_le_bytes());
        }
        Ok(header)
    }

    fn allocations(&self, changes: &Changes, starts: &[u32]) -> Vec<u8> {
        let mut files = BTreeMap::new();
        for (part, start) in self.parts.iter().zip(starts) {
            if let Content::File(id) = part.content {
                files.insert(id, (*start, start.saturating_add(changes.size(part))));
            }
        }
        let bounds = files.into_values().flat_map(|(start, end)| [start, end]);
        bounds.flat_map(u32::to_le_bytes).collect()
    }
}
