use super::Territory;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct Gap {
    pub start: u32,
    pub end: u32,
    pub inside: bool,
}

impl Gap {
    pub fn holds(&self, address: u32) -> bool {
        (self.start..self.end).contains(&address)
    }
}

pub fn gaps(territory: &Territory<'_>) -> Vec<Gap> {
    let mut found = Vec::new();
    let mut reached = territory.image.address;
    for (&start, function) in &territory.functions {
        if reached < start {
            found.push(Gap {
                start: reached,
                end: start,
                inside: false,
            });
        }
        let holes = function.body.holes();
        found.extend(holes.map(|(start, end)| Gap {
            start,
            end,
            inside: true,
        }));
        reached = reached.max(function.body.end());
    }
    if reached < territory.image.end() {
        found.push(Gap {
            start: reached,
            end: territory.image.end(),
            inside: false,
        });
    }
    found
}
