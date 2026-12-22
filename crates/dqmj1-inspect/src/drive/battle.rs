use playdqmj1_core::sim::{
    ActionKind, AiMind, BattleLog, BattleMode, BattleOrder, BattlePrng, BattleState, FighterSpec,
    Inventory, ItemStack, PrngState, ScoutTarget, SkillList, TeamSpec, Traits, choose_skill,
    resolve_scout_attempt, resolve_turn, score_skill, supports_ai_condition,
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

fn skill_kind(id: u8) -> ActionKind {
    [ActionKind::Attack, ActionKind::Defend, ActionKind::PsycheUp]
        .into_iter()
        .zip([0, 218, 220])
        .find(|(_, known)| *known == id)
        .map_or(ActionKind::Skill(id), |(kind, _)| kind)
}

fn order(words: &mut Words<'_>) -> Result<BattleOrder, String> {
    let actor = words.number("actor")?;
    let target = words.number("target")?;
    let kind = words.text("kind")?;
    let id = words.number("id")?;
    let kind = match kind {
        "skill" => skill_kind(id),
        "item" => ActionKind::Item(id),
        other => return Err(format!("unknown kind of order {other}")),
    };
    Ok(BattleOrder {
        actor,
        target,
        kind,
    })
}

fn fighter(mut words: Words<'_>) -> Result<FighterSpec, String> {
    let level = words.number("level")?;
    let [hp, mp, attack, defense, agility, wisdom] = words.numbers("stat")?;
    let family = words.number("family")?;
    let weapon = words.number("weapon")?;
    let traits = Traits::from_bits(words.number("traits")?).ok_or("unknown trait")?;
    let resistances = words.numbers("resistance")?;
    let skills: Vec<u8> = words.rest("skill")?;
    Ok(FighterSpec {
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
    })
}

fn generators(words: &mut Words<'_>) -> Result<BattlePrng, String> {
    let [solo, solo_value, synced, synced_value] = words.numbers("seed")?;
    Ok(BattlePrng::new(
        PrngState::new(solo, solo_value),
        PrngState::new(synced, synced_value),
    ))
}

fn start(text: &str) -> Result<BattleState, String> {
    let mut parts = text.split(';').map(Words::new);
    let mut head = parts.next().ok_or("missing battle")?;
    let mode = BattleMode::from_raw(head.number("mode")?);
    let prng = generators(&mut head)?;
    head.end()?;
    let mut teams = [Vec::new(), Vec::new()];
    let mut stacks = [Vec::new(), Vec::new()];
    for mut part in parts {
        let entry = part.text("entry")?;
        let side: usize = part.number("side")?;
        match entry {
            "fighter" => teams
                .get_mut(side)
                .ok_or("unknown side")?
                .push(fighter(part)?),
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
    BattleState::start(mode, prng, [team(0)?, team(1)?]).map_err(|error| error.to_string())
}

pub fn supported_actions(catalog: &Catalog<'_>) -> Result<String, String> {
    let rules = catalog.battle_rules()?;
    let skills = (0..=u8::MAX).map(skill_kind);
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
        *self.state()?.prng_mut() = generators(&mut words)?;
        words.end()?;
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
        let mut orders = Vec::new();
        while !words.is_empty() {
            orders.push(order(&mut words)?);
        }
        let rules = catalog.battle_rules()?;
        let state = self
            .current
            .as_mut()
            .ok_or_else(|| "no battle has started".to_owned())?;
        resolve_turn(state, &orders, &rules, &mut self.log).map_err(|error| error.to_string())?;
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
        let [slot, tactic, instinct] = words.numbers("mind")?;
        words.end()?;
        let (rules, tables) = (catalog.battle_rules()?, catalog.ai_tables()?);
        let mind = AiMind { tactic, instinct };
        let state = self.state()?;
        let choice =
            choose_skill(state, slot, mind, &tables, &rules).map_err(|error| error.to_string())?;
        Ok(format!(
            "skill={} score={} missing={} {}",
            choice.skill_id,
            choice.score.unwrap_or(i16::MIN),
            choice.missing_conditions,
            snapshot::generators(state)
        ))
    }

    pub fn score(&mut self, mut words: Words<'_>, catalog: &Catalog<'_>) -> Result<String, String> {
        let [slot, tactic, instinct, skill_id] = words.numbers("mind")?;
        words.end()?;
        let (rules, tables) = (catalog.battle_rules()?, catalog.ai_tables()?);
        let mind = AiMind { tactic, instinct };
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
        let result = resolve_scout_attempt(state, &party, target, &rules, &mut self.log)
            .map_err(|error| error.to_string())?;
        Ok(format!(
            "chance={} succeeded={} {}",
            result.raw_bp,
            u8::from(result.succeeded),
            snapshot::generators(state)
        ))
    }
}
