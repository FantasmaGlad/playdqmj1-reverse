use playdqmj1_core::sim::{
    ActionKind, ActionOutcome, BattleMode, MAX_SLOTS, MAX_TURN_EVENTS, PrngState, RESISTANCE_COUNT,
};

pub const TRACE_FORMAT_V1: &str = "dqmj1-trace-v1";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TraceOutcome {
    HitDamage,
    CriticalDamage,
    Absorbed,
    Bounced,
    Immune,
    Guarded,
    TensionUp,
    Healed,
    CuredStatus,
    SkippedDead,
}

impl TraceOutcome {
    pub fn parse(raw: &str) -> Result<Self, String> {
        match raw {
            "hit_damage" => Ok(Self::HitDamage),
            "critical_damage" => Ok(Self::CriticalDamage),
            "absorbed" => Ok(Self::Absorbed),
            "bounced" => Ok(Self::Bounced),
            "immune" => Ok(Self::Immune),
            "guarded" => Ok(Self::Guarded),
            "tension_up" => Ok(Self::TensionUp),
            "healed" => Ok(Self::Healed),
            "cured_status" => Ok(Self::CuredStatus),
            "skipped_dead" => Ok(Self::SkippedDead),
            _ => Err(format!("unknown outcome: {raw}")),
        }
    }

    pub const fn from_action_outcome(outcome: ActionOutcome) -> (Self, u16) {
        match outcome {
            ActionOutcome::HitDamage { amount } => (Self::HitDamage, amount),
            ActionOutcome::CriticalDamage { amount } => (Self::CriticalDamage, amount),
            ActionOutcome::Absorbed { amount } => (Self::Absorbed, amount),
            ActionOutcome::Bounced { amount } => (Self::Bounced, amount),
            ActionOutcome::Immune => (Self::Immune, 0),
            ActionOutcome::Guarded => (Self::Guarded, 0),
            ActionOutcome::TensionUp { stage } => (Self::TensionUp, stage as u16),
            ActionOutcome::Healed { amount } => (Self::Healed, amount),
            ActionOutcome::CuredStatus => (Self::CuredStatus, 0),
            _ => (Self::SkippedDead, 0),
        }
    }

    pub const fn as_str(self) -> &'static str {
        match self {
            Self::HitDamage => "hit_damage",
            Self::CriticalDamage => "critical_damage",
            Self::Absorbed => "absorbed",
            Self::Bounced => "bounced",
            Self::Immune => "immune",
            Self::Guarded => "guarded",
            Self::TensionUp => "tension_up",
            Self::Healed => "healed",
            Self::CuredStatus => "cured_status",
            Self::SkippedDead => "skipped_dead",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct TraceSlot {
    pub slot: u8,
    pub side: u8,
    pub species_id: u16,
    pub level: u8,
    pub hp: u16,
    pub max_hp: u16,
    pub mp: u16,
    pub max_mp: u16,
    pub attack: u16,
    pub defense: u16,
    pub agility: u16,
    pub wisdom: u16,
    pub guarding: bool,
    pub wake_on_damage: bool,
    pub barrier_level: u8,
    pub tension_stage: u8,
    pub resistances: [u8; RESISTANCE_COUNT],
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct TraceAction {
    pub actor: u8,
    pub target: u8,
    pub tokugi_id: u8,
    pub critical: bool,
    pub prng_before: Option<PrngState>,
    pub prng_after: PrngState,
    pub outcome: TraceOutcome,
    pub amount: u16,
    pub target_hp_after: u16,
    pub actor_mp_after: u16,
    pub target_guard_after: bool,
    pub target_wake_after: bool,
}

impl TraceAction {
    pub const fn action_kind(self) -> ActionKind {
        match self.tokugi_id {
            0 => ActionKind::Attack,
            218 => ActionKind::Defend,
            220 => ActionKind::PsycheUp,
            id => ActionKind::Skill(id),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct TracePostSlot {
    pub slot: u8,
    pub hp: u16,
    pub mp: u16,
    pub guarding: bool,
    pub wake_on_damage: bool,
    pub tension_stage: Option<u8>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BattleTrace {
    pub rom_game_code: String,
    pub mode: BattleMode,
    pub turn_before: u16,
    pub player_side_bit: u8,
    pub enemy_side_bit: u8,
    pub prng_solo_before: PrngState,
    pub prng_synced_before: PrngState,
    pub slots: Vec<TraceSlot>,
    pub actions: Vec<TraceAction>,
    pub post_turn: u16,
    pub post_slots: Vec<TracePostSlot>,
}

fn parse_u32_radix(raw: &str) -> Result<u32, String> {
    if let Some(hex) = raw.strip_prefix("0x").or_else(|| raw.strip_prefix("0X")) {
        u32::from_str_radix(hex, 16).map_err(|_| format!("invalid hex u32: {raw}"))
    } else {
        raw.parse::<u32>()
            .map_err(|_| format!("invalid u32: {raw}"))
    }
}

fn parse_u16_radix(raw: &str) -> Result<u16, String> {
    u16::try_from(parse_u32_radix(raw)?).map_err(|_| format!("u16 out of range: {raw}"))
}

fn parse_u8_radix(raw: &str) -> Result<u8, String> {
    u8::try_from(parse_u32_radix(raw)?).map_err(|_| format!("u8 out of range: {raw}"))
}

fn parse_flag(raw: &str) -> Result<bool, String> {
    match raw {
        "0" | "false" => Ok(false),
        "1" | "true" => Ok(true),
        _ => Err(format!("invalid bool flag: {raw}")),
    }
}

fn parse_prng_pair(raw: &str) -> Result<PrngState, String> {
    let (c, v) = raw
        .split_once(':')
        .ok_or_else(|| format!("invalid prng pair: {raw}"))?;
    Ok(PrngState::new(parse_u32_radix(c)?, parse_u32_radix(v)?))
}

fn parse_ratio(raw: &str) -> Result<(u16, u16), String> {
    let (cur, max) = raw
        .split_once('/')
        .ok_or_else(|| format!("invalid ratio: {raw}"))?;
    Ok((parse_u16_radix(cur)?, parse_u16_radix(max)?))
}

fn parse_resistances(raw: &str) -> Result<[u8; RESISTANCE_COUNT], String> {
    let mut res = [1u8; RESISTANCE_COUNT];
    let parts: Vec<&str> = raw.split(',').collect();
    if parts.len() != RESISTANCE_COUNT {
        return Err(format!(
            "expected {RESISTANCE_COUNT} resistances, got {}",
            parts.len()
        ));
    }
    for (idx, item) in parts.iter().enumerate() {
        res[idx] = parse_u8_radix(item)?;
    }
    Ok(res)
}

fn collect_fields<'a>(tokens: &[&'a str]) -> Result<Vec<(&'a str, &'a str)>, String> {
    let mut pairs = Vec::with_capacity(tokens.len());
    for tok in tokens {
        let (k, v) = tok
            .split_once('=')
            .ok_or_else(|| format!("malformed token: {tok}"))?;
        pairs.push((k, v));
    }
    Ok(pairs)
}

fn require_field<'a>(fields: &[(&str, &'a str)], name: &str) -> Result<&'a str, String> {
    optional_field(fields, name).ok_or_else(|| format!("missing field: {name}"))
}

fn parse_slot_line(tokens: &[&str]) -> Result<TraceSlot, String> {
    let fields = collect_fields(tokens)?;
    let slot = parse_u8_radix(require_field(&fields, "slot")?)?;
    if usize::from(slot) >= MAX_SLOTS {
        return Err(format!("slot out of range: {slot}"));
    }
    let (hp, max_hp) = parse_ratio(require_field(&fields, "hp")?)?;
    let (mp_now, mp_cap) = parse_ratio(require_field(&fields, "mp")?)?;
    Ok(TraceSlot {
        slot,
        side: parse_u8_radix(require_field(&fields, "side")?)?,
        species_id: parse_u16_radix(require_field(&fields, "species")?)?,
        level: parse_u8_radix(require_field(&fields, "level")?)?,
        hp,
        max_hp,
        mp: mp_now,
        max_mp: mp_cap,
        attack: parse_u16_radix(require_field(&fields, "atk")?)?,
        defense: parse_u16_radix(require_field(&fields, "def")?)?,
        agility: parse_u16_radix(require_field(&fields, "agi")?)?,
        wisdom: parse_u16_radix(require_field(&fields, "wis")?)?,
        guarding: parse_flag(require_field(&fields, "guard")?)?,
        wake_on_damage: parse_flag(require_field(&fields, "wake")?)?,
        barrier_level: parse_u8_radix(require_field(&fields, "barrier")?)?,
        tension_stage: parse_u8_radix(require_field(&fields, "tension")?)?,
        resistances: parse_resistances(require_field(&fields, "res")?)?,
    })
}

fn parse_action_line(tokens: &[&str]) -> Result<TraceAction, String> {
    let fields = collect_fields(tokens)?;
    let prng_before_raw = require_field(&fields, "prng_before")?;
    let prng_before = if prng_before_raw == "continuous" {
        None
    } else {
        Some(parse_prng_pair(prng_before_raw)?)
    };
    Ok(TraceAction {
        actor: parse_u8_radix(require_field(&fields, "actor")?)?,
        target: parse_u8_radix(require_field(&fields, "target")?)?,
        tokugi_id: parse_u8_radix(require_field(&fields, "tokugi")?)?,
        critical: parse_flag(require_field(&fields, "crit")?)?,
        prng_before,
        prng_after: parse_prng_pair(require_field(&fields, "prng_after")?)?,
        outcome: TraceOutcome::parse(require_field(&fields, "outcome")?)?,
        amount: parse_u16_radix(require_field(&fields, "amount")?)?,
        target_hp_after: parse_u16_radix(require_field(&fields, "target_hp")?)?,
        actor_mp_after: parse_u16_radix(require_field(&fields, "actor_mp")?)?,
        target_guard_after: parse_flag(require_field(&fields, "target_guard")?)?,
        target_wake_after: parse_flag(require_field(&fields, "target_wake")?)?,
    })
}

fn optional_field<'a>(fields: &[(&str, &'a str)], name: &str) -> Option<&'a str> {
    fields
        .iter()
        .find_map(|(k, v)| if *k == name { Some(*v) } else { None })
}

fn parse_post_slot_line(tokens: &[&str]) -> Result<TracePostSlot, String> {
    let fields = collect_fields(tokens)?;
    let slot = parse_u8_radix(require_field(&fields, "post_slot")?)?;
    if usize::from(slot) >= MAX_SLOTS {
        return Err(format!("post_slot out of range: {slot}"));
    }
    let tension_stage = optional_field(&fields, "tension")
        .map(parse_u8_radix)
        .transpose()?;
    Ok(TracePostSlot {
        slot,
        hp: parse_u16_radix(require_field(&fields, "hp")?)?,
        mp: parse_u16_radix(require_field(&fields, "mp")?)?,
        guarding: parse_flag(require_field(&fields, "guard")?)?,
        wake_on_damage: parse_flag(require_field(&fields, "wake")?)?,
        tension_stage,
    })
}

#[derive(Default)]
struct TraceBuilder {
    has_format: bool,
    rom_game_code: Option<String>,
    mode: BattleMode,
    turn_before: u16,
    player_side_bit: u8,
    enemy_side_bit: u8,
    prng_solo_before: PrngState,
    prng_synced_before: PrngState,
    slots: Vec<TraceSlot>,
    actions: Vec<TraceAction>,
    post_turn: Option<u16>,
    post_slots: Vec<TracePostSlot>,
}

impl TraceBuilder {
    fn feed_header_kv(&mut self, key: &str, val: &str) -> Result<(), String> {
        match key {
            "format" => {
                if val != TRACE_FORMAT_V1 {
                    return Err(format!("unsupported trace format: {val}"));
                }
                self.has_format = true;
            }
            "rom_game_code" => self.rom_game_code = Some(val.to_owned()),
            "mode" => self.mode = BattleMode::from_raw(parse_u8_radix(val)?),
            "turn_before" => self.turn_before = parse_u16_radix(val)?,
            "player_side_bit" => self.player_side_bit = parse_u8_radix(val)?,
            "enemy_side_bit" => self.enemy_side_bit = parse_u8_radix(val)?,
            "prng_solo_before" => self.prng_solo_before = parse_prng_pair(val)?,
            "prng_synced_before" => self.prng_synced_before = parse_prng_pair(val)?,
            "post_turn" => self.post_turn = Some(parse_u16_radix(val)?),
            _ => return Err(format!("unknown trace key: {key}")),
        }
        Ok(())
    }

    fn feed_line(&mut self, line: &str) -> Result<(), String> {
        let tokens: Vec<&str> = line.split_whitespace().collect();
        let Some(&first) = tokens.first() else {
            return Ok(());
        };
        if first.starts_with("slot=") {
            let slot = parse_slot_line(&tokens)?;
            if self.slots.iter().any(|s| s.slot == slot.slot) {
                return Err(format!("duplicate slot: {}", slot.slot));
            }
            self.slots.push(slot);
        } else if first == "action" {
            if self.actions.len() >= MAX_TURN_EVENTS {
                return Err(format!("too many actions (max {MAX_TURN_EVENTS})"));
            }
            self.actions.push(parse_action_line(&tokens[1..])?);
        } else if first.starts_with("post_slot=") {
            let post = parse_post_slot_line(&tokens)?;
            if self.post_slots.iter().any(|s| s.slot == post.slot) {
                return Err(format!("duplicate post_slot: {}", post.slot));
            }
            self.post_slots.push(post);
        } else if tokens.len() == 1
            && let Some((k, v)) = first.split_once('=')
        {
            self.feed_header_kv(k, v)?;
        } else {
            return Err(format!("unrecognized trace line: {line}"));
        }
        Ok(())
    }

    fn finish(self) -> Result<BattleTrace, String> {
        if !self.has_format {
            return Err(format!("missing format={TRACE_FORMAT_V1} header"));
        }
        let rom_game_code = self
            .rom_game_code
            .ok_or_else(|| "missing rom_game_code".to_owned())?;
        let post_turn = self
            .post_turn
            .ok_or_else(|| "missing post_turn".to_owned())?;
        if self.slots.is_empty() {
            return Err("trace contains no active slots".to_owned());
        }
        Ok(BattleTrace {
            rom_game_code,
            mode: self.mode,
            turn_before: self.turn_before,
            player_side_bit: self.player_side_bit,
            enemy_side_bit: self.enemy_side_bit,
            prng_solo_before: self.prng_solo_before,
            prng_synced_before: self.prng_synced_before,
            slots: self.slots,
            actions: self.actions,
            post_turn,
            post_slots: self.post_slots,
        })
    }
}

pub fn parse_trace(text: &str) -> Result<BattleTrace, String> {
    let mut builder = TraceBuilder::default();
    for (idx, raw_line) in text.lines().enumerate() {
        let line = raw_line.trim();
        if line.is_empty() {
            continue;
        }
        builder
            .feed_line(line)
            .map_err(|err| format!("line {}: {err}", idx + 1))?;
    }
    builder.finish()
}
