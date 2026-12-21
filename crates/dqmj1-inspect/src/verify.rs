use std::fmt::Write as _;

use playdqmj1_core::formats::tables::growth::DamageTable;
use playdqmj1_core::formats::tables::skill::TokugiTable;
use playdqmj1_core::nds::Rom;
use playdqmj1_core::sim::damage::{
    apply_resistance_and_guard, eval_critical_base, eval_physical_base, eval_spell_base,
};
use playdqmj1_core::sim::{
    BattleMode, BattlePrng, BattleRules, BattleState, Combatant, CombatantFlags, EventBuffer,
    PrngState, ResistanceOutcome, SlotAction, end_turn, resolve_action,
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
    Ok(BattleRules::new(dmg, tok))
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

fn parse_arg_u32(args: &[String], idx: usize) -> Result<u32, String> {
    let raw = args
        .get(idx)
        .ok_or_else(|| format!("missing argument at index {idx}"))?;
    if let Some(hex) = raw.strip_prefix("0x").or_else(|| raw.strip_prefix("0X")) {
        u32::from_str_radix(hex, 16).map_err(|_| format!("invalid hex: {raw}"))
    } else {
        raw.parse::<u32>()
            .map_err(|_| format!("invalid integer: {raw}"))
    }
}

fn parse_arg_u16(args: &[String], idx: usize) -> Result<u16, String> {
    u16::try_from(parse_arg_u32(args, idx)?).map_err(|_| format!("u16 overflow at index {idx}"))
}

fn parse_arg_u8(args: &[String], idx: usize) -> Result<u8, String> {
    u8::try_from(parse_arg_u32(args, idx)?).map_err(|_| format!("u8 overflow at index {idx}"))
}

fn build_formula_pair(args: &[String]) -> Result<(Combatant, Combatant, BattlePrng), String> {
    let atk = parse_arg_u16(args, 1)?;
    let def = parse_arg_u16(args, 2)?;
    let attacker = Combatant {
        flags: CombatantFlags::new(CombatantFlags::ACTIVE),
        side: 0,
        level: parse_arg_u8(args, 4)?,
        hp: 100,
        max_hp: 100,
        mp: 50,
        max_mp: 50,
        attack: atk,
        defense: def,
        wisdom: parse_arg_u16(args, 3)?,
        tension_stage: parse_arg_u8(args, 5)?,
        ..Combatant::default()
    };
    let defender = Combatant {
        flags: CombatantFlags::new(CombatantFlags::ACTIVE),
        side: 1,
        hp: 100,
        max_hp: 100,
        defense: def,
        resistances: [parse_arg_u8(args, 7)?; 20],
        ..Combatant::default()
    };
    let seed = PrngState::new(parse_arg_u32(args, 8)?, parse_arg_u32(args, 9)?);
    Ok((attacker, defender, BattlePrng::new(seed, seed)))
}

const fn resistance_outcome_parts(res: ResistanceOutcome) -> (&'static str, i16) {
    match res {
        ResistanceOutcome::Damage(v) => ("damage", v),
        ResistanceOutcome::Immune => ("immune", 0),
        ResistanceOutcome::Bounced(v) => ("bounced", v),
        ResistanceOutcome::Absorbed(v) => ("absorbed", v),
    }
}

pub fn eval_formula_cli(rom: &Rom<'_>, args: &[String]) -> Result<String, String> {
    if args.len() != 10 {
        return Err(
            "usage: dqmj1-inspect eval-formula <rom.nds> <phys|crit|spell> <atk> <def> <wis> <lvl> <tension> <tokugi> <res_tier> <prng_cnt> <prng_val>"
                .to_owned(),
        );
    }
    let rules = parse_rom_rules(rom)?;
    let profile = rules
        .tokugi_profile(parse_arg_u8(args, 6)?)
        .map_err(|err| format!("profile error: {err}"))?;
    let (attacker, defender, mut prng) = build_formula_pair(args)?;
    let raw = match args[0].as_str() {
        "phys" => eval_physical_base(
            &attacker,
            &defender,
            &profile,
            BattleMode::WifiSynced,
            0,
            &mut prng,
        ),
        "crit" => eval_critical_base(
            &attacker,
            &defender,
            &profile,
            BattleMode::WifiSynced,
            0,
            4,
            &mut prng,
        ),
        "spell" => eval_spell_base(
            &attacker,
            &defender,
            &profile,
            BattleMode::WifiSynced,
            0,
            4,
            &mut prng,
        ),
        other => return Err(format!("unknown formula kind: {other}")),
    };
    let (res_kind, final_val) = resistance_outcome_parts(apply_resistance_and_guard(
        raw,
        &defender,
        &profile,
        BattleMode::WifiSynced,
        4,
        0,
    ));
    Ok(format!(
        "core_rev={CORE_REV} raw={raw} outcome={res_kind} final={final_val} prng_cnt={:#x} prng_val={:#x}\n",
        prng.synced.counter, prng.synced.value
    ))
}
