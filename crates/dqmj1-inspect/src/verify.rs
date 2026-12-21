use std::fmt::Write as _;

use playdqmj1_core::formats::tables::growth::{DamageItemTable, DamageTable};
use playdqmj1_core::formats::tables::item::ItemTable;
use playdqmj1_core::formats::tables::skill::TokugiTable;
use playdqmj1_core::nds::Rom;
use playdqmj1_core::sim::{
    BattlePrng, BattleRules, BattleState, Combatant, CombatantFlags, EventBuffer, PrngState,
    SlotAction, end_turn, resolve_action,
};

use crate::CORE_REV;
use crate::trace::{BattleTrace, TraceAction, TraceOutcome, TracePostSlot, TraceSlot};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct TraceReport {
    pub actions_verified: usize,
    pub pre_digest: u64,
    pub post_digest: u64,
    pub turn_after: u16,
}

fn slot_to_combatant(slot: &TraceSlot) -> Combatant {
    let mut bits = CombatantFlags::ACTIVE;
    if slot.guarding {
        bits |= CombatantFlags::GUARDING;
    }
    if slot.wake_on_damage {
        bits |= CombatantFlags::WAKE_ON_DAMAGE;
    }
    Combatant {
        flags: CombatantFlags::new(bits),
        side: slot.side,
        species_id: slot.species_id,
        level: slot.level,
        hp: slot.hp,
        max_hp: slot.max_hp,
        mp: slot.mp,
        max_mp: slot.max_mp,
        attack: slot.attack,
        defense: slot.defense,
        agility: slot.agility,
        wisdom: slot.wisdom,
        resistances: slot.resistances,
        barrier_level: slot.barrier_level,
        tension_stage: slot.tension_stage,
        element_boost_mask: 0,
        ..Combatant::default()
    }
}

fn build_initial_state(trace: &BattleTrace) -> BattleState {
    let mut state = BattleState {
        mode: trace.mode,
        turn: trace.turn_before,
        player_side_bit: trace.player_side_bit,
        enemy_side_bit: trace.enemy_side_bit,
        prng: BattlePrng::new(trace.prng_solo_before, trace.prng_synced_before),
        ..BattleState::default()
    };
    for slot in &trace.slots {
        state.combatants[usize::from(slot.slot)] = slot_to_combatant(slot);
    }
    state
}

fn active_prng(state: &BattleState) -> PrngState {
    if state.mode.uses_synced_prng() {
        state.prng.synced
    } else {
        state.prng.solo
    }
}

fn set_active_prng(state: &mut BattleState, prng: PrngState) {
    if state.mode.uses_synced_prng() {
        state.prng.synced = prng;
    } else {
        state.prng.solo = prng;
    }
}

fn verify_action_step(
    idx: usize,
    state: &mut BattleState,
    expected: &TraceAction,
    rules: &BattleRules<'_>,
    events: &mut EventBuffer,
) -> Result<(), String> {
    if let Some(before) = expected.prng_before {
        set_active_prng(state, before);
    }
    let before_len = events.as_slice().len();
    resolve_action(
        state,
        SlotAction {
            actor: expected.actor,
            target: expected.target,
            kind: expected.action_kind(),
            critical: expected.critical,
        },
        rules,
        events,
    )
    .map_err(|err| format!("divergence at action {idx}: sim error {err}"))?;
    let event = events
        .as_slice()
        .get(before_len)
        .ok_or_else(|| format!("divergence at action {idx}: missing event"))?;
    let (got_outcome, got_amount) = TraceOutcome::from_action_outcome(event.outcome);
    if got_outcome != expected.outcome {
        return Err(format!(
            "divergence at action {idx} field outcome: expected {}, got {}",
            expected.outcome.as_str(),
            got_outcome.as_str()
        ));
    }
    if got_amount != expected.amount {
        return Err(format!(
            "divergence at action {idx} field amount: expected {}, got {got_amount}",
            expected.amount
        ));
    }
    verify_action_post_state(idx, state, expected)
}

fn verify_action_post_state(
    idx: usize,
    state: &BattleState,
    expected: &TraceAction,
) -> Result<(), String> {
    let got_prng = active_prng(state);
    if got_prng != expected.prng_after {
        return Err(format!(
            "divergence at action {idx} field prng_after: expected {:#x}:{:#x}, got {:#x}:{:#x}",
            expected.prng_after.counter,
            expected.prng_after.value,
            got_prng.counter,
            got_prng.value
        ));
    }
    let target = state
        .slot(expected.target)
        .map_err(|err| format!("divergence at action {idx}: {err}"))?;
    let actor = state
        .slot(expected.actor)
        .map_err(|err| format!("divergence at action {idx}: {err}"))?;
    if target.hp != expected.target_hp_after {
        return Err(format!(
            "divergence at action {idx} field target_hp: expected {}, got {}",
            expected.target_hp_after, target.hp
        ));
    }
    if actor.mp != expected.actor_mp_after {
        return Err(format!(
            "divergence at action {idx} field actor_mp: expected {}, got {}",
            expected.actor_mp_after, actor.mp
        ));
    }
    if target.is_guarding() != expected.target_guard_after {
        return Err(format!(
            "divergence at action {idx} field target_guard: expected {}, got {}",
            expected.target_guard_after,
            target.is_guarding()
        ));
    }
    let got_wake = target.flags.contains(CombatantFlags::WAKE_ON_DAMAGE);
    if got_wake != expected.target_wake_after {
        return Err(format!(
            "divergence at action {idx} field target_wake: expected {}, got {got_wake}",
            expected.target_wake_after
        ));
    }
    Ok(())
}

fn verify_post_slot(state: &BattleState, expected: TracePostSlot) -> Result<(), String> {
    let got = state
        .slot(expected.slot)
        .map_err(|err| format!("divergence at post_slot {}: {err}", expected.slot))?;
    if got.hp != expected.hp {
        return Err(format!(
            "divergence at post_slot {} field hp: expected {}, got {}",
            expected.slot, expected.hp, got.hp
        ));
    }
    if got.mp != expected.mp {
        return Err(format!(
            "divergence at post_slot {} field mp: expected {}, got {}",
            expected.slot, expected.mp, got.mp
        ));
    }
    if got.is_guarding() != expected.guarding {
        return Err(format!(
            "divergence at post_slot {} field guard: expected {}, got {}",
            expected.slot,
            expected.guarding,
            got.is_guarding()
        ));
    }
    let got_wake = got.flags.contains(CombatantFlags::WAKE_ON_DAMAGE);
    if got_wake != expected.wake_on_damage {
        return Err(format!(
            "divergence at post_slot {} field wake: expected {}, got {got_wake}",
            expected.slot, expected.wake_on_damage
        ));
    }
    if let Some(expected_tension) = expected.tension_stage
        && got.tension_stage != expected_tension
    {
        return Err(format!(
            "divergence at post_slot {} field tension: expected {expected_tension}, got {}",
            expected.slot, got.tension_stage
        ));
    }
    Ok(())
}

pub fn verify_battle_trace(
    rules: &BattleRules<'_>,
    trace: &BattleTrace,
) -> Result<TraceReport, String> {
    let mut state = build_initial_state(trace);
    let pre_digest = state.state_digest();
    let mut events = EventBuffer::new();
    for (idx, action) in trace.actions.iter().enumerate() {
        verify_action_step(idx, &mut state, action, rules, &mut events)?;
    }
    end_turn(&mut state);
    if state.turn != trace.post_turn {
        return Err(format!(
            "divergence at field post_turn: expected {}, got {}",
            trace.post_turn, state.turn
        ));
    }
    for &post in &trace.post_slots {
        verify_post_slot(&state, post)?;
    }
    Ok(TraceReport {
        actions_verified: trace.actions.len(),
        pre_digest,
        post_digest: state.state_digest(),
        turn_after: state.turn,
    })
}

pub fn parse_rom_rules<'a>(rom: &'a Rom<'a>) -> Result<BattleRules<'a>, String> {
    let fs = rom.nitrofs();
    let dmg_raw = fs
        .file_by_path("DamageTbl.bin")
        .ok_or_else(|| "missing DamageTbl.bin".to_owned())?
        .map_err(|err| format!("nds error: {err}"))?;
    let tok_raw = fs
        .file_by_path("TokugiDataTbl.bin")
        .ok_or_else(|| "missing TokugiDataTbl.bin".to_owned())?
        .map_err(|err| format!("nds error: {err}"))?;
    let dmg = DamageTable::parse(dmg_raw).map_err(|err| format!("damage table error: {err}"))?;
    let tok = TokugiTable::parse(tok_raw).map_err(|err| format!("tokugi table error: {err}"))?;
    let mut rules = BattleRules::new(dmg, tok);
    if let (Some(di_res), Some(it_res)) = (
        fs.file_by_path("DamageItemTbl.bin"),
        fs.file_by_path("ItemTbl.bin"),
    ) {
        let di_raw = di_res.map_err(|err| format!("nds error: {err}"))?;
        let it_raw = it_res.map_err(|err| format!("nds error: {err}"))?;
        let dmg_items = DamageItemTable::parse(di_raw)
            .map_err(|err| format!("damage item table error: {err}"))?;
        let items = ItemTable::parse(it_raw).map_err(|err| format!("item table error: {err}"))?;
        rules = rules.with_items(dmg_items, items);
    }
    Ok(rules)
}

pub fn format_trace_report(rom: &Rom<'_>, trace: &BattleTrace) -> Result<String, String> {
    let got_code = rom.header().game_code_str();
    if got_code != trace.rom_game_code {
        return Err(format!(
            "rom game_code mismatch: expected {}, got {got_code}",
            trace.rom_game_code
        ));
    }
    let rules = parse_rom_rules(rom)?;
    let report = verify_battle_trace(&rules, trace)?;
    let mut out = String::new();
    let _ = writeln!(out, "core_rev={CORE_REV}");
    let _ = writeln!(out, "rom_game_code={got_code}");
    let _ = writeln!(out, "actions={}", report.actions_verified);
    let _ = writeln!(out, "turn_after={}", report.turn_after);
    let _ = writeln!(out, "pre_digest={:#018x}", report.pre_digest);
    let _ = writeln!(out, "post_digest={:#018x}", report.post_digest);
    let _ = writeln!(out, "status=OK");
    Ok(out)
}
