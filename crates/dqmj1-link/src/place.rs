use dqmj1_map::image::Module;

pub const ITCM_END: u32 = 0x0200_0000;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Hole {
    pub start: u32,
    pub end: u32,
}

impl Hole {
    fn fit(self, size: u32, align: u32) -> Option<u32> {
        let start = self.start.checked_next_multiple_of(align.max(1))?;
        (start.checked_add(size)? <= self.end).then_some(start)
    }

    fn left(self) -> u32 {
        self.end.saturating_sub(self.start)
    }
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Pool(Vec<Hole>);

impl Pool {
    pub fn add(&mut self, start: u32, end: u32) {
        if start < end {
            self.0.push(Hole { start, end });
        }
    }

    pub fn holes(&self) -> &[Hole] {
        &self.0
    }

    pub fn smallest(&mut self, size: u32, align: u32) -> Option<u32> {
        let fitting = self
            .0
            .iter_mut()
            .filter(|hole| hole.fit(size, align).is_some());
        take(fitting.min_by_key(|hole| hole.left())?, size, align)
    }

    pub fn first(&mut self, size: u32, align: u32) -> Option<u32> {
        let mut fitting = self.0.iter_mut();
        take(
            fitting.find(|hole| hole.fit(size, align).is_some())?,
            size,
            align,
        )
    }
}

fn take(hole: &mut Hole, size: u32, align: u32) -> Option<u32> {
    let start = hole.fit(size, align)?;
    hole.start = start + size;
    Some(start)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Placed {
    pub object: usize,
    pub section: usize,
    pub module: Module,
    pub address: u32,
}
