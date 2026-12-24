use crate::flow::Reach;

const WORD: u32 = 4;

pub fn is_copy(accesses: &[Reach], reach: &Reach) -> bool {
    let mut turns = reach.steps.iter();
    turns.any(|turn| {
        let other_side =
            |other: &Reach| other.writes != reach.writes && copies(accesses, other, *turn);
        copies(accesses, reach, *turn) && accesses.iter().any(other_side)
    })
}

fn copies(accesses: &[Reach], reach: &Reach, turn: u32) -> bool {
    let place = |reach: &Reach| (i64::from(reach.offset), i64::from(reach.width));
    let beside = accesses.iter().filter(|other| {
        (other.base, other.writes, &other.steps) == (reach.base, reach.writes, &reach.steps)
            && other.width >= WORD
    });
    let mut words: Vec<(i64, i64)> = beside.map(place).collect();
    words.sort_unstable();
    let whole = |start: i64| {
        let last = start + i64::from(turn);
        let end = words.iter().fold(start, |end, (offset, width)| {
            let follows = *offset == end && end + width <= last;
            if follows { end + width } else { end }
        });
        let (offset, width) = place(reach);
        end == last && start <= offset && offset + width <= last
    };
    let mut starts = words.iter().map(|(offset, _)| *offset);
    reach.width >= WORD && reach.steps.contains(&turn) && starts.any(whole)
}
