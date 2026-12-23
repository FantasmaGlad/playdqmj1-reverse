use playdqmj1_core::formats::tables::ai::{
    AI_ACTION_LEN, AI_CORRECT_LEN, AI_INTEL_LEN, AI_PATTERN_BLOCK_BYTES, AI_RULE_SIZE,
    AI_TARGET_ALLY_LEN, AI_TARGET_ENEMY_LEN, AI_TARGET_ITEM_LEN, AiTables,
};
use playdqmj1_core::sim::{
    ActionKind, AiMind, BattleLog, BattleMode, BattleOrder, BattlePrng, BattleState, FighterSpec,
    FoeScript, Inventory, ItemStack, MAX_SLOTS, PrngState, SIDE_SLOTS, ScoutTarget, SkillList,
    TeamSpec, Traits, TurnMinds, choose_skill, choose_target, resolve_scout_attempt,
    resolve_turn_with_minds, score_skill, supports_ai_condition,
};

use super::catalog::Catalog;
use super::snapshot;
use super::words::Words;

const AI_CONDITIONS: u16 = 320;
const ITEM_RULES: u8 = 19;

#[derive(Default)]
pub struct Arena {
    current: Option<BattleState>,
    kept: Option<BattleState>,
    log: BattleLog,
}

enum Command {
    Order(BattleOrder),
    Mind(usize, AiMind),
}

fn command(words: &mut Words<'_>) -> Result<Command, String> {
    let actor: u8 = words.number("actor")?;
    let target = words.number("target")?;
    let kind = words.text("kind")?;
    let id = words.number("id")?;
    let kind = match kind {
        "skill" => ActionKind::from_skill(id),
        "item" => ActionKind::Item(id),
        "mind" => {
            let mind = AiMind { tactic: id };
            return Ok(Command::Mind(usize::from(actor), mind));
        }
        other => return Err(format!("unknown kind of order {other}")),
    };
    Ok(Command::Order(BattleOrder {
        actor,
        target,
        kind,
    }))
}

fn fighter(mut words: Words<'_>) -> Result<(FighterSpec, FoeScript), String> {
    let level = words.number("level")?;
    let [hp, mp, attack, defense, agility, wisdom] = words.numbers("stat")?;
    let family = words.number("family")?;
    let weapon = words.number("weapon")?;
    let traits = Traits::from_bits(words.number("traits")?).ok_or("unknown trait")?;
    let [instinct, pattern] = words.numbers("instinct")?;
    let script = FoeScript {
        actions: words.numbers("action")?,
        pattern,
        instinct,
    };
    let resistances = words.numbers("resistance")?;
    let skills: Vec<u8> = words.rest("skill")?;
    let spec = FighterSpec {
        level,
        max_hp: hp,
        max_mp: mp,
        attack,
        defense,
        agility,
        wisdom,
        family,
        weapon,
        traits,
        resistances,
        skills: SkillList::new(&skills).map_err(|error| error.to_string())?,
        ..FighterSpec::default()
    };
    Ok((spec, script))
}

pub fn generators(words: &mut Words<'_>) -> Result<BattlePrng, String> {
    let [solo, solo_value, synced, synced_value] = words.numbers("seed")?;
    Ok(BattlePrng::new(
        PrngState::new(solo, solo_value),
        PrngState::new(synced, synced_value),
    ))
}

fn start(text: &str) -> Result<BattleState, String> {
    let mut parts = text.split(';').map(Words::new);
    let mut head = parts.next().ok_or("missing battle")?;
    let mode = BattleMode::from_raw(head.number("mode")?).ok_or("unknown mode")?;
    let prng = generators(&mut head)?;
    head.end()?;
    let mut teams = [Vec::new(), Vec::new()];
    let mut stacks = [Vec::new(), Vec::new()];
    let mut scripts = [Vec::new(), Vec::new()];
    for mut part in parts {
        let entry = part.text("entry")?;
        let side: usize = part.number("side")?;
        match entry {
            "fighter" => {
                let team = teams.get_mut(side).ok_or("unknown side")?;
                let (spec, script) = fighter(part)?;
                team.push(spec);
                scripts[side].push(script);
            }
            "item" => {
                let [item_id, count] = part.numbers("stack")?;
                part.end()?;
                let stack = ItemStack { item_id, count };
                stacks.get_mut(side).ok_or("unknown side")?.push(stack);
            }
            other => return Err(format!("unknown battle entry {other}")),
        }
    }
    let team = |side: usize| -> Result<TeamSpec<'_>, String> {
        Ok(TeamSpec {
            fighters: &teams[side],
            items: Inventory::new(&stacks[side]).map_err(|error| error.to_string())?,
        })
    };
    let mut state =
        BattleState::start(mode, prng, [team(0)?, team(1)?]).map_err(|error| error.to_string())?;
    for (first, side) in [0, SIDE_SLOTS].into_iter().zip(&scripts) {
        for (slot, &script) in (first..).zip(side) {
            let slot = u8::try_from(slot).map_err(|error| error.to_string())?;
            state
                .set_script(slot, script)
                .map_err(|error| error.to_string())?;
        }
    }
    Ok(state)
}

pub fn supported_actions(catalog: &Catalog<'_>) -> Result<String, String> {
    let rules = catalog.battle_rules()?;
    let skills = (0..=u8::MAX).map(ActionKind::from_skill);
    let items = (0..ITEM_RULES).map(ActionKind::Item);
    let flags = skills.chain(items).map(|kind| rules.supports(kind));
    Ok(flags.map(|known| if known { '1' } else { '0' }).collect())
}

pub fn supported_conditions() -> String {
    (0..AI_CONDITIONS)
        .map(|id| if supports_ai_condition(id) { '1' } else { '0' })
        .collect()
}

impl Arena {
    fn state(&mut self) -> Result<&mut BattleState, String> {
        self.current
            .as_mut()
            .ok_or_else(|| "no battle has started".to_owned())
    }

    pub fn start(&mut self, text: &str) -> Result<String, String> {
        self.current = Some(start(text)?);
        self.kept = None;
        Ok("ok".to_owned())
    }

    pub fn seed(&mut self, mut words: Words<'_>) -> Result<String, String> {
        let prng = generators(&mut words)?;
        words.end()?;
        self.state()?.set_prng(prng);
        Ok("ok".to_owned())
    }

    pub fn keep(&mut self) -> Result<String, String> {
        self.kept = Some(*self.state()?);
        Ok("ok".to_owned())
    }

    pub fn rewind(&mut self) -> Result<String, String> {
        self.current = Some(self.kept.ok_or("no battle was kept")?);
        Ok("ok".to_owned())
    }

    pub fn turn(&mut self, mut words: Words<'_>, catalog: &Catalog<'_>) -> Result<String, String> {
        let (mut orders, mut minds) = (Vec::new(), [None; MAX_SLOTS]);
        while !words.is_empty() {
            match command(&mut words)? {
                Command::Order(order) => orders.push(order),
                Command::Mind(slot, mind) => {
                    *minds.get_mut(slot).ok_or("unknown slot")? = Some(mind);
                }
            }
        }
        let (rules, tables) = (catalog.battle_rules()?, catalog.ai_tables()?);
        let minds = TurnMinds { tables, minds };
        let state = self
            .current
            .as_mut()
            .ok_or_else(|| "no battle has started".to_owned())?;
        let mut log = BattleLog::default();
        resolve_turn_with_minds(state, &orders, &minds, &rules, &mut log)
            .map_err(|error| error.to_string())?;
        self.log = log;
        Ok(snapshot::turn(state, &self.log))
    }

    pub fn events(&self) -> String {
        let events = self.log.as_slice().iter();
        events
            .map(|event| format!("{event:?}"))
            .collect::<Vec<_>>()
            .join("; ")
    }

    pub fn choose(
        &mut self,
        mut words: Words<'_>,
        catalog: &Catalog<'_>,
    ) -> Result<String, String> {
        let [slot, tactic] = words.numbers("mind")?;
        words.end()?;
        let (rules, tables) = (catalog.battle_rules()?, catalog.ai_tables()?);
        let mind = AiMind { tactic };
        let state = self.state()?;
        let choice =
            choose_skill(state, slot, mind, &tables, &rules).map_err(|error| error.to_string())?;
        let skill = (0..=u8::MAX)
            .find(|&id| ActionKind::from_skill(id) == choice.order.kind)
            .ok_or("the choice is not a skill")?;
        Ok(format!(
            "skill={skill} target={} score={} missing={} {}",
            choice.order.target,
            choice.score.unwrap_or(i16::MIN),
            choice.missing_conditions,
            snapshot::generators(state)
        ))
    }

    pub fn score(&mut self, mut words: Words<'_>, catalog: &Catalog<'_>) -> Result<String, String> {
        let [slot, tactic, skill_id] = words.numbers("mind")?;
        words.end()?;
        let (rules, tables) = (catalog.battle_rules()?, catalog.ai_tables()?);
        let mind = AiMind { tactic };
        let state = self.state()?;
        let score = score_skill(state, slot, mind, skill_id, &tables, &rules)
            .map_err(|error| error.to_string())?;
        Ok(format!(
            "skill={skill_id} score={} missing={} {}",
            score.score.unwrap_or(i16::MIN),
            score.missing_conditions,
            snapshot::generators(state)
        ))
    }

    pub fn aim(&self, mut words: Words<'_>, catalog: &Catalog<'_>) -> Result<String, String> {
        let slot = words.number("slot")?;
        let skills: Vec<u8> = words.rest("skill")?;
        let rules = catalog.battle_rules()?;
        let state = self.current.ok_or("no battle has started")?;
        let aims = skills.into_iter().map(|skill_id| {
            let mut state = state;
            let target = choose_target(&mut state, slot, skill_id, &rules)
                .map_err(|error| error.to_string())?;
            Ok(format!("{target}:{}", state.generator().counter))
        });
        aims.collect::<Result<Vec<_>, String>>()
            .map(|aims| aims.join(" "))
    }

    pub fn verdicts(&self, mut words: Words<'_>, catalog: &Catalog<'_>) -> Result<String, String> {
        let [slot, tactic, skill_id] = words.numbers("mind")?;
        words.end()?;
        let rules = catalog.battle_rules()?;
        let state = self.current.ok_or("no battle has started")?;
        let mind = AiMind { tactic };
        let mut verdicts = Vec::new();
        for id in (0..AI_CONDITIONS).filter(|&id| supports_ai_condition(id)) {
            let mut pattern = [u8::MAX; AI_PATTERN_BLOCK_BYTES];
            let [low, high] = id.to_le_bytes();
            pattern[..AI_RULE_SIZE].copy_from_slice(&[low, high, 1, 0, 0, 0]);
            let tables = AiTables::parse(
                &[0; AI_ACTION_LEN],
                &[0; AI_CORRECT_LEN],
                &[1; AI_INTEL_LEN],
                &pattern,
                &[0; AI_TARGET_ALLY_LEN],
                &[0; AI_TARGET_ENEMY_LEN],
                &[0; AI_TARGET_ITEM_LEN],
            )
            .map_err(|error| error.to_string())?;
            let mut state = state;
            let before = state.generator().counter;
            let score = score_skill(&mut state, slot, mind, skill_id, &tables, &rules)
                .map_err(|error| error.to_string())?;
            let truth = score.score.unwrap_or(-1);
            let draws = state.generator().counter.wrapping_sub(before);
            verdicts.push(format!("{id}={truth}:{draws}"));
        }
        Ok(verdicts.join(" "))
    }

    pub fn scout(&mut self, mut words: Words<'_>, catalog: &Catalog<'_>) -> Result<String, String> {
        let target = ScoutTarget {
            slot: words.number("target")?,
            rate: words.number("rate")?,
            owned_count: words.number("owned count")?,
        };
        let party: Vec<u8> = words.rest("scout")?;
        let rules = catalog.battle_rules()?;
        let state = self
            .current
            .as_mut()
            .ok_or_else(|| "no battle has started".to_owned())?;
        let mut log = BattleLog::default();
        let result = resolve_scout_attempt(state, &party, target, &rules, &mut log)
            .map_err(|error| error.to_string())?;
        self.log = log;
        Ok(format!(
            "chance={} succeeded={} {}",
            result.raw_bp,
            u8::from(result.succeeded),
            snapshot::generators(state)
        ))
    }
}
