type Attributes = &'static [(u8, u8)];

const SHAPES: [(u8, u8, Attributes); 11] = [
    (0x11, 1, &[]),
    (0x24, 0, &[(0x0B, 0x0B), (0x3E, 0x0B), (0x03, 0x08)]),
    (0x13, 1, &[(0x03, 0x08), (0x0B, 0x0B)]),
    (0x0D, 0, &[(0x03, 0x08), (0x49, 0x13), (0x38, 0x0B)]),
    (
        0x0D,
        0,
        &[(0x03, 0x08), (0x49, 0x13), (0x0D, 0x0B), (0x6B, 0x0B)],
    ),
    (0x01, 1, &[(0x49, 0x13)]),
    (0x21, 0, &[(0x2F, 0x0B)]),
    (0x0F, 0, &[(0x0B, 0x0B), (0x49, 0x13)]),
    (0x34, 0, &[(0x03, 0x08), (0x49, 0x13)]),
    (0x2E, 1, &[(0x03, 0x08), (0x49, 0x13)]),
    (0x05, 0, &[(0x49, 0x13)]),
];
const UNIT: [u8; 12] = [0, 0, 0, 0, 5, 0, 1, 4, 0, 0, 0, 0];
const UNSIGNED: u8 = 7;
const SIGNED: u8 = 5;

pub struct Field {
    pub name: &'static str,
    pub signed: bool,
    pub width: u8,
    pub offset: u8,
    pub bits: Option<u8>,
    pub count: Option<u8>,
}

pub const fn field(name: &'static str, width: u8, offset: u8) -> Field {
    Field {
        name,
        signed: false,
        width,
        offset,
        bits: None,
        count: None,
    }
}

pub fn fields() -> Vec<Field> {
    vec![
        field("count", 2, 0),
        Field {
            signed: true,
            ..field("gain", 2, 2)
        },
        Field {
            bits: Some(4),
            ..field("low", 1, 4)
        },
        Field {
            count: Some(3),
            ..field("unknown_5", 1, 5)
        },
        field("last", 2, 8),
    ]
}

struct Writer(Vec<u8>);

impl Writer {
    fn entry(&mut self, shape: u8, text: Option<&str>, values: &[u8]) -> u32 {
        let start = u32::try_from(self.0.len()).unwrap_or(0);
        self.0.push(shape);
        if let Some(text) = text {
            self.0.extend(text.bytes());
            self.0.push(0);
        }
        self.0.extend(values);
        start
    }

    fn named(&mut self, shape: u8, text: &str, target: u32, values: &[u8]) -> u32 {
        let start = self.entry(shape, Some(text), &target.to_le_bytes());
        self.0.extend(values);
        start
    }

    fn scalar(&mut self, width: u8, signed: bool) -> u32 {
        let encoding = if signed { SIGNED } else { UNSIGNED };
        let start = self.entry(2, None, &[width, encoding]);
        self.0.push(0);
        start
    }

    fn array(&mut self, item: u32, count: u8) -> u32 {
        let start = self.entry(6, None, &item.to_le_bytes());
        self.entry(7, None, &[count - 1, 0]);
        start
    }
}

fn abbreviations() -> Vec<u8> {
    let mut bytes = Vec::new();
    for (code, (tag, children, fields)) in (1_u8..).zip(SHAPES) {
        bytes.extend([code, tag, children]);
        bytes.extend(fields.iter().flat_map(|(name, form)| [*name, *form]));
        bytes.extend([0, 0]);
    }
    bytes.push(0);
    bytes
}

fn information(fields: &[Field], size: u8) -> Vec<u8> {
    let mut writer = Writer(UNIT.to_vec());
    writer.entry(1, None, &[]);
    let types: Vec<u32> = fields
        .iter()
        .map(|field| {
            let item = writer.scalar(field.width, field.signed);
            field.count.map_or(item, |count| writer.array(item, count))
        })
        .collect();
    let thing = writer.entry(3, Some("thing"), &[size]);
    for (field, target) in fields.iter().zip(types) {
        match field.bits {
            Some(bits) => writer.named(5, field.name, target, &[bits, field.offset * 8]),
            None => writer.named(4, field.name, target, &[field.offset]),
        };
    }
    writer.0.push(0);
    let pointer = writer.entry(8, None, &[4]);
    writer.0.extend(thing.to_le_bytes());
    let things = writer.array(thing, 2);
    writer.named(9, "things", things, &[]);
    writer.named(9, "chosen", pointer, &[]);
    writer.named(10, "choose", pointer, &[]);
    writer.entry(11, None, &pointer.to_le_bytes());
    writer.0.extend([0, 0]);
    let length = u32::try_from(writer.0.len() - 4).unwrap_or(0);
    writer.0[..4].copy_from_slice(&length.to_le_bytes());
    writer.0
}

pub fn object(fields: &[Field], size: u8) -> Vec<u8> {
    let names = b"\0.names\0.debug_info\0.debug_abbrev\0".to_vec();
    let sections = [
        (1_u32, names),
        (8, information(fields, size)),
        (20, abbreviations()),
    ];
    let mut file = vec![0x7F, b'E', b'L', b'F', 1, 1, 1];
    file.resize(16, 0);
    file.extend([1, 0, 40, 0]);
    file.resize(52, 0);
    let mut headers = vec![0; 40];
    for (name, bytes) in sections {
        let start = u32::try_from(file.len()).unwrap_or(0);
        let length = u32::try_from(bytes.len()).unwrap_or(0);
        let header = [name, 1, 0, 0, start, length, 0, 0, 1, 0];
        headers.extend(header.iter().flat_map(|word| word.to_le_bytes()));
        file.extend(bytes);
    }
    let table = u32::try_from(file.len()).unwrap_or(0);
    file[0x20..0x24].copy_from_slice(&table.to_le_bytes());
    file[0x30] = 4;
    file[0x32] = 1;
    file.extend(headers);
    file
}
