use playdqmj1_core::sim::{
    BattleLog, BattlePrng, BattleState, BattleWinner, ChangeSource, Effect, LogEvent, MissCause,
    StatKind,
};

const MEMBER_SLOTS: [u8; 6] = [0, 1, 2, 4, 5, 6];

fn fighter_fields(state: &BattleState, slot: u8, fields: &mut Vec<String>) {
    let (Some(own), Some(shown)) = (state.monster_view(slot), state.foe_view(slot)) else {
        return;
    };
    let mut field = |name: &str, value: String| fields.push(format!("{slot}.{name}={value}"));
    field("alive", u8::from(shown.alive).to_string());
    for (name, value) in [
        ("hp", own.hp),
        ("mp", own.mp),
        ("attack", own.attack),
        ("defense", own.defense),
        ("agility", own.agility),
        ("wisdom", own.wisdom),
        ("tension", u16::from(own.tension)),
        (
            "learned",
            u16::from(state.learned_skill(slot).unwrap_or_default()),
        ),
    ] {
        field(name, value.to_string());
    }
    for &effect in Effect::ALL {
        let (level, turns) = (own.effects.level(effect), own.effects.turns(effect));
        field(&format!("{effect:?}"), format!("{level}:{turns}"));
    }
    for &kind in StatKind::ALL {
        let shift = own.stages.get(kind);
        field(
            &format!("{kind:?}"),
            format!("{}:{}", shift.level, shift.turns),
        );
    }
}

fn side_fields(state: &BattleState, side: u8, fields: &mut Vec<String>) {
    let Some(view) = state.side_view(side) else {
        return;
    };
    let interceptor = view
        .interceptor
        .map_or_else(|| "none".to_owned(), |slot| slot.to_string());
    fields.push(format!("side{side}.headwind={}", u8::from(view.headwind)));
    fields.push(format!("side{side}.sealed={}", u8::from(view.sealed)));
    fields.push(format!("side{side}.interceptor={interceptor}"));
}

fn stock(state: &BattleState, side: u8) -> String {
    let stacks = state.inventory(side).map_or(&[][..], |own| own.as_slice());
    let shown = stacks
        .iter()
        .map(|stack| format!("{}x{}", stack.item_id, stack.count));
    shown.collect::<Vec<_>>().join(",")
}

fn winner(log: &BattleLog) -> String {
    let ended = log.as_slice().iter().find_map(|event| match *event {
        LogEvent::BattleEnded { winner } => Some(winner),
        _ => None,
    });
    match ended {
        None => "none".to_owned(),
        Some(BattleWinner::Side(side)) => side.to_string(),
        Some(BattleWinner::Draw) => "draw".to_owned(),
    }
}

fn criticals(log: &BattleLog) -> String {
    let mut striker = None;
    let mut shown = Vec::new();
    for event in log.as_slice() {
        match *event {
            LogEvent::ActionStarted { actor, .. } => striker = Some(actor),
            LogEvent::Damaged { critical: true, .. } => {
                shown.push(striker.map_or_else(|| "none".to_owned(), |slot| slot.to_string()));
            }
            _ => {}
        }
    }
    shown.join(",")
}

fn lost(log: &BattleLog) -> String {
    let shown = log.as_slice().iter().filter_map(|event| match *event {
        LogEvent::ActionLost { actor, cause } => Some(format!("{actor}:{cause:?}")),
        _ => None,
    });
    shown.collect::<Vec<_>>().join(",")
}

fn missed(log: &BattleLog) -> String {
    let shown = log.as_slice().iter().filter_map(|event| match *event {
        LogEvent::Missed {
            target,
            cause: cause @ (MissCause::Evaded | MissCause::Blindness),
        } => Some(format!("{target}:{cause:?}")),
        _ => None,
    });
    shown.collect::<Vec<_>>().join(",")
}

fn amounts(log: &BattleLog) -> String {
    let shown = log.as_slice().iter().filter_map(|event| match *event {
        LogEvent::Damaged {
            amount,
            source: ChangeSource::Action | ChangeSource::Reflection | ChangeSource::Riposte,
            ..
        } => Some(format!("-{amount}")),
        LogEvent::Healed {
            amount,
            source: ChangeSource::Action | ChangeSource::Reflection | ChangeSource::Absorption,
            ..
        } => Some(format!("+{amount}")),
        _ => None,
    });
    shown.collect::<Vec<_>>().join(",")
}

pub fn generators(state: &BattleState) -> String {
    prng(state.prng())
}

pub fn prng(prng: &BattlePrng) -> String {
    let (solo, synced) = (prng.solo, prng.synced);
    format!(
        "solo={}:{} synced={}:{}",
        solo.counter, solo.value, synced.counter, synced.value
    )
}

pub fn turn(state: &BattleState, log: &BattleLog) -> String {
    let mut fields = Vec::new();
    for slot in MEMBER_SLOTS {
        fighter_fields(state, slot, &mut fields);
    }
    for side in [0, 1] {
        side_fields(state, side, &mut fields);
        fields.push(format!("stock{side}={}", stock(state, side)));
    }
    fields.push(generators(state));
    for (name, told) in [
        ("amounts", amounts(log)),
        ("criticals", criticals(log)),
        ("lost", lost(log)),
        ("missed", missed(log)),
        ("winner", winner(log)),
    ] {
        fields.push(format!("{name}={told}"));
    }
    fields.push(format!("events={}", log.as_slice().len()));
    fields.join(" ")
}
