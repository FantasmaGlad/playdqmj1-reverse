use super::ledger::{Key, Ledger};
use crate::facts::Place;
use crate::image::Module;

const APART_IN_THE_GAME: usize = 7;
const APART_IN_THE_KIT: usize = 12;
const TRIVIAL_BYTES: u32 = 8;
const SCRIPT_RUNNERS: [Key; 3] = [
    (Module::Overlay0, 0x021C_0D70),
    (Module::Overlay0, 0x021C_9824),
    (Module::Overlay0, 0x021C_AD7C),
];
const NOT_OF_THE_GAME: &str = "the function it cites is not of the game";
const UNUSED: &str = "it does not use the data";
const CITED_UNUSED: &str = "the function it cites does not use it";
const REACHED: &str = "a function that is not of the game reaches the data";
const REACHES: &str = "it reaches data of the game";

pub const SHARED_ADDRESS: &str = "another module has a function at the same address";
const ON_A_TABLE: &str = "The table at ";
pub const TABLE_OF_THE_GAME: &str =
    "The table at @, which @ of the game reads, holds its address at @.";
pub const TABLE_OF_THE_KIT: &str =
    "The table at @, which @ of the kit reads, holds its address at @.";

pub type Proof = Result<(), &'static str>;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Side {
    Game,
    Kit,
    Outside,
    Free,
}

pub fn require(holds: bool, reason: &'static str) -> Proof {
    holds.then_some(()).ok_or(reason)
}

pub fn prove(ledger: &Ledger<'_>, own: Key, sentence: &str, places: &[Key]) -> (Side, Proof) {
    if let Some(proven) = prove_by_table(ledger, own, sentence, places) {
        return proven;
    }
    let of_the_game = prove_by_use(ledger, own, sentence, places)
        .or_else(|| prove_by_neighbours(ledger, own, sentence, places));
    if let Some(proof) = of_the_game {
        return (Side::Game, proof);
    }
    prove_outside(ledger, own, sentence, places).map_or_else(
        || (Side::Free, free(sentence)),
        |proof| (Side::Outside, proof),
    )
}

fn free(sentence: &str) -> Proof {
    require(
        !sentence.starts_with(ON_A_TABLE),
        "its evidence on a table is not a sentence that the check knows",
    )
}

fn prove_by_table(
    ledger: &Ledger<'_>,
    own: Key,
    sentence: &str,
    places: &[Key],
) -> Option<(Side, Proof)> {
    let [table, user, word] = places else {
        return None;
    };
    let (side, read) = match sentence {
        TABLE_OF_THE_GAME => (Side::Game, used_by_game(ledger, *table, *user)),
        TABLE_OF_THE_KIT => (Side::Kit, used_by_kit(ledger, *table, *user)),
        _ => return None,
    };
    let held = require(
        ledger.holds_entry(*table, *word),
        "the table holds no such word",
    );
    let alone = require(ledger.aims_at_one_function(table.0, own), SHARED_ADDRESS);
    Some((side, read.and(held).and(alone)))
}

fn prove_by_use(ledger: &Ledger<'_>, own: Key, sentence: &str, places: &[Key]) -> Option<Proof> {
    let reads = |data: Key| require(ledger.uses(own, data), UNUSED);
    let kept = |data: Key| require(ledger.only_the_game_reaches(place(data)), REACHED);
    Some(match (sentence, places) {
        ("Calls @, a function of the game.", [target]) => called(ledger, own, *target),
        (
            "@, a function of the game, calls it, and it works on the record of the event scripts, 0x10c bytes per thread at the offset 0x470.",
            [caller],
        ) => run_by_script(ledger, own, *caller),
        ("Uses the variable at @, as @ does, a function of the game.", [data, user]) => {
            reads(*data)
                .and_then(|()| used_by_game(ledger, *data, *user))
                .and_then(|()| kept(*data))
        }
        (
            "Uses the data at @, among those of the game, which no function of the kit reaches.",
            [data],
        ) => reads(*data).and_then(|()| kept(*data)),
        ("@, a function of the game, takes its address.", [user]) => {
            used_by_game(ledger, own, *user)
        }
        ("Names a file of the cartridge, whose name is at @.", [name]) => reads(*name),
        ("@, a function of the game, reaches it, and no function of the kit does.", [user]) => {
            used_by_game(ledger, own, *user).and_then(|()| kept(own))
        }
        ("Lies among the data of the game, which no function of the kit reaches.", []) => kept(own),
        _ => return None,
    })
}

fn run_by_script(ledger: &Ledger<'_>, own: Key, caller: Key) -> Proof {
    require(
        SCRIPT_RUNNERS.contains(&caller) && own.0 == caller.0,
        "the function it cites does not run the scripts",
    )?;
    called(ledger, caller, own)
}

fn called(ledger: &Ledger<'_>, caller: Key, target: Key) -> Proof {
    require(ledger.calls(caller, target), "the map has no such call")?;
    let both = ledger.is_game(caller) && ledger.is_game(target);
    require(both, NOT_OF_THE_GAME)
}

fn used_by_game(ledger: &Ledger<'_>, data: Key, user: Key) -> Proof {
    require(ledger.uses(user, data), CITED_UNUSED)?;
    require(ledger.is_game(user), NOT_OF_THE_GAME)
}

fn used_by_kit(ledger: &Ledger<'_>, data: Key, user: Key) -> Proof {
    require(ledger.uses(user, data), CITED_UNUSED)?;
    require(
        ledger.is_kit(user),
        "the function it cites is not of the kit",
    )
}

fn prove_by_neighbours(
    ledger: &Ledger<'_>,
    own: Key,
    sentence: &str,
    places: &[Key],
) -> Option<Proof> {
    Some(match (sentence, places) {
        (
            "Lies between @ and @, both of the game. It reaches no register and no data of the kit.",
            [first, last],
        ) => between_game(ledger, own, (*first, *last), None),
        (
            "Lies between @ and @, both of the game. It reaches no register, and shares no data with a function that is not of the game, but the table at @, which @ of the game reads too.",
            [first, last, table, user],
        ) => used_by_game(ledger, *table, *user)
            .and_then(|()| between_game(ledger, own, (*first, *last), Some(*table))),
        _ => return None,
    })
}

fn between_game(ledger: &Ledger<'_>, own: Key, bounds: (Key, Key), shared: Option<Key>) -> Proof {
    let others = ledger
        .others_between(bounds.0, own, bounds.1)
        .filter(|others| others.len() < APART_IN_THE_GAME)
        .ok_or("it does not lie between them, seven functions apart at most")?;
    require(
        ledger.is_game(bounds.0) && ledger.is_game(bounds.1),
        "the functions it cites are not both of the game",
    )?;
    let mut others = others.into_iter();
    require(
        !others.any(|other| ledger.is_noted_apart_from_the_game(other)),
        "a function between them is not of the game",
    )?;
    let mut data = ledger.data_of(own);
    require(
        data.all(|data| Some(data) == shared.map(place) || ledger.only_the_game_reaches(data)),
        REACHED,
    )?;
    let size = ledger.function(own).map_or(0, |facts| facts.span.size);
    require(
        size <= TRIVIAL_BYTES || ledger.is_the_only_body(own),
        "the image holds the same body elsewhere",
    )
}

fn prove_outside(ledger: &Ledger<'_>, own: Key, sentence: &str, places: &[Key]) -> Option<Proof> {
    Some(match (sentence, places) {
        ("@ calls it, and no function of the kit calls the game.", [caller]) => {
            require(ledger.calls(*caller, own), "the map has no such call")
                .and_then(|()| from_outside(ledger, *caller))
        }
        (
            "Uses the variable at @, as @ of the kit does. No function of the game reaches it.",
            [data, user],
        ) => kit_variable(ledger, own, *data, *user),
        (
            "Lies between @ and @, both of the kit. It reaches nothing of the game."
            | "Lies between @ and @, neither of the game. It reaches nothing of the game.",
            [first, last],
        ) => between_kit(ledger, own, *first, *last),
        ("Names the kit or the library, text at @.", [text]) => {
            require(ledger.uses(own, *text), UNUSED)
        }
        (
            "Reaches the register @. It calls no function of the game and reaches none of its data."
            | "Reaches the shared memory at @. It calls no function of the game and reaches none of its data.",
            [],
        ) => shares_nothing(ledger, own),
        ("@, not of the game, reaches it.", [user]) => {
            require(ledger.uses(*user, own), CITED_UNUSED)
                .and_then(|()| from_outside(ledger, *user))
        }
        _ => return None,
    })
}

fn from_outside(ledger: &Ledger<'_>, witness: Key) -> Proof {
    require(
        ledger.is_outsider(witness),
        "the function it cites may be of the game",
    )
}

fn kit_variable(ledger: &Ledger<'_>, own: Key, data: Key, user: Key) -> Proof {
    require(
        ledger.uses(own, data) && ledger.uses(user, data),
        "the two functions do not use the data",
    )?;
    from_outside(ledger, user)?;
    let reached = ledger.the_game_reaches(place(data));
    require(!reached, "a function of the game reaches the data")
}

fn between_kit(ledger: &Ledger<'_>, own: Key, first: Key, last: Key) -> Proof {
    let others = ledger
        .others_between(first, own, last)
        .filter(|others| others.len() < APART_IN_THE_KIT)
        .ok_or("it does not lie between them, twelve functions apart at most")?;
    from_outside(ledger, first)?;
    from_outside(ledger, last)?;
    require(
        !others.into_iter().any(|other| ledger.is_game(other)),
        "a function between them is of the game",
    )?;
    shares_nothing(ledger, own)
}

fn shares_nothing(ledger: &Ledger<'_>, own: Key) -> Proof {
    let mut data = ledger.data_of(own);
    require(!data.any(|data| ledger.the_game_reaches(data)), REACHES)
}

const fn place(key: Key) -> Place {
    Place {
        module: Some(key.0),
        address: key.1,
    }
}
