pub type Fields = fn(&mut Unit) -> Vec<Field>;
type Attributes = &'static [(u8, u8)];

const TEXT: u8 = 0x08;
const BYTE: u8 = 0x0B;
const ENTRY: u8 = 0x13;
const PRESENT: u8 = 0x19;
const ADDRESS: u8 = 0x01;
const NAME: (u8, u8) = (0x03, TEXT);
const SIZE: (u8, u8) = (0x0B, BYTE);
const TYPE: (u8, u8) = (0x49, ENTRY);
const EXTERNAL: (u8, u8) = (0x3F, PRESENT);
const SHAPES: [(u8, u8, Attributes); 21] = [
    (0x11, 1, &[]),
    (0x24, 0, &[SIZE, (0x3E, BYTE), NAME]),
    (0x13, 1, &[NAME, SIZE]),
    (0x0D, 0, &[NAME, TYPE, (0x38, BYTE)]),
    (0x0D, 0, &[NAME, TYPE, (0x0D, BYTE), (0x6B, BYTE)]),
    (0x01, 1, &[TYPE]),
    (0x21, 0, &[(0x2F, BYTE)]),
    (0x0F, 0, &[SIZE, TYPE]),
    (0x34, 0, &[NAME, TYPE, EXTERNAL]),
    (0x2E, 1, &[NAME, TYPE, EXTERNAL]),
    (0x05, 0, &[TYPE]),
    (0x2E, 1, &[NAME, TYPE, EXTERNAL, (0x11, ADDRESS)]),
    (0x34, 0, &[NAME, TYPE]),
    (0x04, 0, &[SIZE, (0x3E, BYTE)]),
    (0x0F, 0, &[SIZE]),
    (0x2E, 1, &[(0x31, ENTRY), (0x11, ADDRESS)]),
    (0x13, 0, &[NAME, (0x3C, PRESENT)]),
    (0x04, 0, &[TYPE, SIZE]),
    (0x21, 0, &[]),
    (0x2E, 1, &[NAME, TYPE, (0x11, ADDRESS)]),
    (0x34, 0, &[(0x47, ENTRY), TYPE]),
];
const UNIT: [u8; 12] = [0, 0, 0, 0, 5, 0, 1, 4, 0, 0, 0, 0];
pub const UNSIGNED: u8 = 7;
pub const SIGNED: u8 = 5;

pub struct Field {
    pub name: &'static str,
    pub shape: u32,
    pub offset: u8,
    pub bits: Option<u8>,
}

pub const fn field(name: &'static str, shape: u32, offset: u8) -> Field {
    Field {
        name,
        shape,
        offset,
        bits: None,
    }
}

pub struct Unit(Vec<u8>);

impl Unit {
    pub fn new() -> Self {
        let mut unit = Self(UNIT.to_vec());
        unit.entry(1, None, &[], &[]);
        unit
    }

    fn entry(&mut self, shape: u8, name: Option<&str>, types: &[u32], rest: &[u8]) -> u32 {
        let start = u32::try_from(self.0.len()).unwrap_or(0);
        self.0.push(shape);
        if let Some(name) = name {
            self.0.extend(name.bytes());
            self.0.push(0);
        }
        self.0
            .extend(types.iter().flat_map(|target| target.to_le_bytes()));
        self.0.extend(rest);
        start
    }

    fn close(&mut self) {
        self.0.push(0);
    }

    pub fn scalar(&mut self, size: u8, encoding: u8) -> u32 {
        self.entry(2, None, &[], &[size, encoding, 0])
    }

    pub fn enumeration(&mut self, size: u8, encoding: u8) -> u32 {
        self.entry(14, None, &[], &[size, encoding])
    }

    pub fn enumeration_of(&mut self, base: u32, size: u8) -> u32 {
        self.entry(18, None, &[base], &[size])
    }

    pub fn incomplete(&mut self, name: &str) -> u32 {
        self.entry(17, Some(name), &[], &[])
    }

    pub fn open_array(&mut self, item: u32) -> u32 {
        let start = self.entry(6, None, &[item], &[]);
        self.entry(19, None, &[], &[]);
        self.close();
        start
    }

    pub fn array(&mut self, item: u32, count: u8) -> u32 {
        let start = self.entry(6, None, &[item], &[]);
        self.entry(7, None, &[], &[count - 1]);
        self.close();
        start
    }

    pub fn pointer(&mut self, target: u32) -> u32 {
        let start = self.entry(8, None, &[], &[4]);
        self.0.extend(target.to_le_bytes());
        start
    }

    pub fn pointer_to_next(&mut self) -> u32 {
        let next = self.0.len() + 6;
        self.pointer(u32::try_from(next).unwrap_or(0))
    }

    pub fn untyped_pointer(&mut self) -> u32 {
        self.entry(15, None, &[], &[4])
    }

    pub fn group(&mut self, name: &str, size: u8, fields: &[Field]) -> u32 {
        let start = self.entry(3, Some(name), &[], &[size]);
        for field in fields {
            match field.bits {
                Some(bits) => {
                    self.entry(5, Some(field.name), &[field.shape], &[bits, field.offset])
                }
                None => self.entry(4, Some(field.name), &[field.shape], &[field.offset]),
            };
        }
        self.close();
        start
    }

    pub fn variable(&mut self, name: &str, shape: u32) -> u32 {
        self.entry(9, Some(name), &[shape], &[])
    }

    pub fn defined_variable(&mut self, declared: u32, shape: u32) {
        self.entry(21, None, &[declared, shape], &[]);
    }

    pub fn hidden_variable(&mut self, name: &str, shape: u32) {
        self.entry(13, Some(name), &[shape], &[]);
    }

    pub fn function(&mut self, name: &str, result: u32, parameters: &[u32]) -> u32 {
        let start = self.entry(10, Some(name), &[result], &[]);
        for parameter in parameters {
            self.entry(11, None, &[*parameter], &[]);
        }
        self.close();
        start
    }

    pub fn written(&mut self, name: &str, result: u32, local: (&str, u32)) {
        self.entry(12, Some(name), &[result], &[0; 4]);
        self.variable(local.0, local.1);
        self.hidden_variable(local.0, local.1);
        self.close();
    }

    pub fn hidden_function(&mut self, name: &str, result: u32) {
        self.entry(20, Some(name), &[result], &[0; 4]);
        self.close();
    }

    pub fn body_of(&mut self, declared: u32) {
        self.entry(16, None, &[declared], &[0; 4]);
        self.close();
    }

    pub fn build(self) -> Vec<u8> {
        self.build_with(1, 0, 1)
    }

    pub fn build_with(mut self, kind: u32, flags: u32, second: u32) -> Vec<u8> {
        self.close();
        let length = u32::try_from(self.0.len() - 4).unwrap_or(0);
        self.0[..4].copy_from_slice(&length.to_le_bytes());
        let names = b"\0.names\0.rela.debug_info\0.debug_info\0.debug_abbrev\0".to_vec();
        let sections = [
            (1_u32, 1, 0, names),
            (25, second, flags, self.0),
            (37, 1, 0, abbreviations()),
            (8, kind, 0, vec![0; 12]),
        ];
        file(&sections)
    }
}

fn file(sections: &[(u32, u32, u32, Vec<u8>)]) -> Vec<u8> {
    let mut file = vec![0x7F, b'E', b'L', b'F', 1, 1, 1];
    file.resize(16, 0);
    file.extend([1, 0, 40, 0]);
    file.resize(52, 0);
    let mut headers = vec![0; 40];
    for (name, kind, flags, bytes) in sections {
        let start = u32::try_from(file.len()).unwrap_or(0);
        let length = u32::try_from(bytes.len()).unwrap_or(0);
        let header = [*name, *kind, *flags, 0, start, length, 0, 0, 1, 0];
        headers.extend(header.iter().flat_map(|word| word.to_le_bytes()));
        file.extend(bytes);
    }
    let table = u32::try_from(file.len()).unwrap_or(0);
    file[0x20..0x24].copy_from_slice(&table.to_le_bytes());
    file[0x30] = 5;
    file[0x32] = 1;
    file.extend(headers);
    file
}

fn abbreviations() -> Vec<u8> {
    let mut bytes = Vec::new();
    for (code, (tag, children, attributes)) in (1_u8..).zip(SHAPES) {
        bytes.extend([code, tag, children]);
        bytes.extend(attributes.iter().flat_map(|(name, form)| [*name, *form]));
        bytes.extend([0, 0]);
    }
    bytes.push(0);
    bytes
}
