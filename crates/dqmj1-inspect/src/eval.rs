use playdqmj1_core::nds::Rom;
use playdqmj1_core::sim::damage::{
    apply_resistance_and_guard, eval_critical_base, eval_physical_base, eval_spell_base,
};
use playdqmj1_core::sim::{
    BattleMode, BattlePrng, Combatant, CombatantFlags, InitiativeEntry, PrngState,
    ResistanceOutcome, compute_initiative_score, eval_item_heal, eval_scout_contribution_bp,
    roll_scout_success, sort_turn_order,
};

use crate::CORE_REV;
use crate::verify::parse_rom_rules;

fn parse_u32_str(raw: &str) -> Result<u32, String> {
    if let Some(hex) = raw.strip_prefix("0x").or_else(|| raw.strip_prefix("0X")) {
        u32::from_str_radix(hex, 16).map_err(|_| format!("invalid hex: {raw}"))
    } else {
        raw.parse::<u32>()
            .map_err(|_| format!("invalid integer: {raw}"))
    }
}

fn parse_arg_u32(args: &[String], idx: usize) -> Result<u32, String> {
    let raw = args
        .get(idx)
        .ok_or_else(|| format!("missing argument at index {idx}"))?;
    parse_u32_str(raw)
}

fn parse_arg_i16(args: &[String], idx: usize) -> Result<i16, String> {
    let raw = args
        .get(idx)
        .ok_or_else(|| format!("missing argument at index {idx}"))?;
    raw.parse::<i16>()
        .map_err(|_| format!("invalid i16: {raw}"))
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

fn eval_formula_raw(
    kind: &str,
    attacker: &Combatant,
    defender: &Combatant,
    profile: &playdqmj1_core::sim::TokugiProfile,
    prng: &mut BattlePrng,
) -> Result<i16, String> {
    match kind {
        "phys" => Ok(eval_physical_base(
            attacker,
            defender,
            profile,
            BattleMode::WifiSynced,
            0,
            prng,
        )),
        "crit" => Ok(eval_critical_base(
            attacker,
            defender,
            profile,
            BattleMode::WifiSynced,
            0,
            4,
            prng,
        )),
        "spell" => Ok(eval_spell_base(
            attacker,
            defender,
            profile,
            BattleMode::WifiSynced,
            0,
            4,
            prng,
        )),
        other => Err(format!("unknown formula kind: {other}")),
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
    let raw = eval_formula_raw(args[0].as_str(), &attacker, &defender, &profile, &mut prng)?;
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

pub fn eval_item_cli(rom: &Rom<'_>, args: &[String]) -> Result<String, String> {
    if args.len() != 3 {
        return Err(
            "usage: dqmj1-inspect eval-item <rom.nds> <item_id> <prng_cnt> <prng_val>".to_owned(),
        );
    }
    let rules = parse_rom_rules(rom)?;
    let items = rules.items().ok_or_else(|| "missing ItemTbl".to_owned())?;
    let item_id = parse_arg_u8(args, 0)?;
    let entry = items
        .get(usize::from(item_id))
        .ok_or_else(|| format!("item out of range: {item_id}"))?;
    let seed = PrngState::new(parse_arg_u32(args, 1)?, parse_arg_u32(args, 2)?);
    let mut prng = BattlePrng::new(seed, seed);
    let min_val = entry.min_effect();
    let max_val = entry.max_effect();
    let heal = eval_item_heal(min_val, max_val, &mut prng, true);
    Ok(format!(
        "core_rev={CORE_REV} item={item_id} min={min_val} max={max_val} heal={heal} prng_cnt={:#x} prng_val={:#x}\n",
        prng.synced.counter, prng.synced.value
    ))
}

pub fn eval_scout_cli(args: &[String]) -> Result<String, String> {
    if args.len() != 11 {
        return Err(
            "usage: dqmj1-inspect eval-scout <rom.nds> <dmg> <atk_atk> <tgt_atk> <tgt_hp> <tgt_max_hp> <tgt_init_hp> <scout_rate> <owned> <prng_cnt> <prng_val> <synced>"
                .to_owned(),
        );
    }
    let dmg = parse_arg_i16(args, 0)?;
    let attacker = Combatant {
        flags: CombatantFlags::new(CombatantFlags::ACTIVE),
        attack: parse_arg_u16(args, 1)?,
        hp: 100,
        max_hp: 100,
        ..Combatant::default()
    };
    let target = Combatant {
        flags: CombatantFlags::new(CombatantFlags::ACTIVE),
        side: 1,
        attack: parse_arg_u16(args, 2)?,
        hp: parse_arg_u16(args, 3)?,
        max_hp: parse_arg_u16(args, 4)?,
        initial_hp: parse_arg_u16(args, 5)?,
        scout_rate: parse_arg_u8(args, 6)?,
        ..Combatant::default()
    };
    let owned = parse_arg_u16(args, 7)?;
    let seed = PrngState::new(parse_arg_u32(args, 8)?, parse_arg_u32(args, 9)?);
    let synced = parse_arg_u8(args, 10)? != 0;
    let mut prng = BattlePrng::new(seed, seed);
    let bp = eval_scout_contribution_bp(dmg, &attacker, &target, owned);
    let rolled = roll_scout_success(bp, &mut prng, synced);
    let after = if synced { prng.synced } else { prng.solo };
    let ok = u8::from(rolled.succeeded);
    Ok(format!(
        "core_rev={CORE_REV} bp={bp} rounded_bp={} roll={} ok={ok} prng_cnt={:#x} prng_val={:#x}\n",
        rolled.rounded_bp, rolled.roll, after.counter, after.value
    ))
}

fn parse_init_triple(raw: &str) -> Result<(u8, u16, u8), String> {
    let parts: Vec<&str> = raw.split(':').collect();
    if parts.len() != 3 {
        return Err(format!("expected slot:agi:tokugi, got {raw}"));
    }
    let slot = u8::try_from(parse_u32_str(parts[0])?).map_err(|_| format!("bad slot: {raw}"))?;
    let agi = u16::try_from(parse_u32_str(parts[1])?).map_err(|_| format!("bad agi: {raw}"))?;
    let tid = u8::try_from(parse_u32_str(parts[2])?).map_err(|_| format!("bad tokugi: {raw}"))?;
    Ok((slot, agi, tid))
}

pub fn eval_init_cli(rom: &Rom<'_>, args: &[String]) -> Result<String, String> {
    if args.len() < 3 {
        return Err(
            "usage: dqmj1-inspect eval-init <rom.nds> <prng_cnt> <prng_val> <slot:agi:tokugi>..."
                .to_owned(),
        );
    }
    let rules = parse_rom_rules(rom)?;
    let seed = PrngState::new(parse_arg_u32(args, 0)?, parse_arg_u32(args, 1)?);
    let mut prng = BattlePrng::new(seed, seed);
    let mut scores = Vec::with_capacity(args.len() - 2);
    for raw in &args[2..] {
        let (slot, agi, tid) = parse_init_triple(raw)?;
        let flags = rules
            .tokugi_profile(tid)
            .map_err(|err| format!("profile error: {err}"))?
            .flags;
        let unit = Combatant {
            flags: CombatantFlags::new(CombatantFlags::ACTIVE),
            agility: agi,
            ..Combatant::default()
        };
        let score = compute_initiative_score(slot, &unit, tid, flags, &mut prng, true);
        scores.push(format!("{slot}:{score}"));
    }
    Ok(format!(
        "core_rev={CORE_REV} scores={} prng_cnt={:#x} prng_val={:#x}\n",
        scores.join(","),
        prng.synced.counter,
        prng.synced.value
    ))
}

pub fn eval_init_sort_cli(args: &[String]) -> Result<String, String> {
    if args.len() < 3 {
        return Err(
            "usage: dqmj1-inspect eval-init-sort <rom.nds> <prng_cnt> <prng_val> <slot:score>..."
                .to_owned(),
        );
    }
    let seed = PrngState::new(parse_arg_u32(args, 0)?, parse_arg_u32(args, 1)?);
    let mut prng = BattlePrng::new(seed, seed);
    let mut entries = Vec::with_capacity(args.len() - 2);
    for raw in &args[2..] {
        let (slot_s, score_s) = raw
            .split_once(':')
            .ok_or_else(|| format!("expected slot:score, got {raw}"))?;
        let slot = u8::try_from(parse_u32_str(slot_s)?).map_err(|_| format!("bad slot: {raw}"))?;
        let score = score_s
            .parse::<i16>()
            .map_err(|_| format!("bad score: {raw}"))?;
        entries.push(InitiativeEntry {
            slot,
            tokugi_id: 0,
            score,
        });
    }
    sort_turn_order(&mut entries, &mut prng, true);
    let order: Vec<String> = entries.iter().map(|e| e.slot.to_string()).collect();
    let scores: Vec<String> = entries.iter().map(|e| e.score.to_string()).collect();
    Ok(format!(
        "core_rev={CORE_REV} order={} scores={} prng_cnt={:#x} prng_val={:#x}\n",
        order.join(","),
        scores.join(","),
        prng.synced.counter,
        prng.synced.value
    ))
}
