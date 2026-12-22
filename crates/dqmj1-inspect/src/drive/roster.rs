use playdqmj1_core::sim::{
    BattleMode, BattlePrng, BattleState, FighterSpec, FighterStats, Inventory, MemberFault,
    MonsterOrigin, RosterRules, SkillGroup, TeamMember, TeamRefusal, TeamSpec, Traits,
};

use super::words::{Words, list};

fn origin(words: &mut Words<'_>) -> Result<MonsterOrigin, String> {
    let species_id = words.number("species")?;
    let [level, synthesis] = words.numbers("origin")?;
    let mut skill_groups = [SkillGroup::default(); 3];
    for slot in &mut skill_groups {
        let [group, points] = words.numbers("skill group")?;
        *slot = SkillGroup { group, points };
    }
    Ok(MonsterOrigin {
        species_id,
        level,
        synthesis,
        skill_groups,
    })
}

fn member(mut words: Words<'_>) -> Result<TeamMember, String> {
    let origin = origin(&mut words)?;
    let weapon = words.number("weapon")?;
    let traits = Traits::from_bits(words.number("traits")?).ok_or("unknown trait")?;
    let stats = FighterStats::from_array(words.numbers("stat")?);
    words.end()?;
    Ok(TeamMember {
        origin,
        weapon,
        traits,
        stats,
    })
}

const fn fault_name(fault: MemberFault) -> &'static str {
    match fault {
        MemberFault::Species => "species",
        MemberFault::Synthesis => "synthesis",
        MemberFault::Level => "level",
        MemberFault::Groups => "groups",
        MemberFault::Points => "points",
        MemberFault::Origin => "origin",
        MemberFault::Traits => "traits",
        MemberFault::Weapon => "weapon",
        MemberFault::Stats => "stats",
    }
}

fn describe(fighter: &FighterSpec) -> String {
    format!(
        "{}/{}",
        list(fighter.resistances),
        list(fighter.skills.as_slice())
    )
}

pub fn judge(text: &str, rules: &RosterRules<'_>) -> Result<String, String> {
    let members = text
        .split(';')
        .map(|part| member(Words::new(part)))
        .collect::<Result<Vec<_>, _>>()?;
    match rules.judge(&members, &Inventory::default()) {
        Ok(()) => {}
        Err(TeamRefusal::Member { index, fault }) => {
            return Ok(format!("refused={index}:{}", fault_name(fault)));
        }
        Err(refusal) => return Err(refusal.to_string()),
    }
    let fighters = members
        .iter()
        .map(|member| rules.fighter(member))
        .collect::<Result<Vec<_>, _>>()
        .map_err(|fault| fault.to_string())?;
    let team = TeamSpec {
        fighters: &fighters,
        items: Inventory::default(),
    };
    BattleState::start(BattleMode::Arena, BattlePrng::default(), [team, team])
        .map_err(|error| error.to_string())?;
    let shown: Vec<String> = fighters.iter().map(describe).collect();
    Ok(format!("accepted={}", shown.join(" ")))
}

pub fn range(mut words: Words<'_>, rules: &RosterRules<'_>) -> Result<String, String> {
    let origin = origin(&mut words)?;
    let weapon = words.number("weapon")?;
    words.end()?;
    let bounds = rules.stat_range(&origin, weapon);
    let [low, high] = bounds.map_err(|fault| fault.to_string())?;
    Ok(format!(
        "low={} high={}",
        list(low.to_array()),
        list(high.to_array())
    ))
}
