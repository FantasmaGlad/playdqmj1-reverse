use dqmj1_inspect::CORE_REV;
use dqmj1_inspect::trace::parse_trace;
use dqmj1_inspect::verify::verify_battle_trace;
use playdqmj1_core::formats::tables::growth::DamageTable;
use playdqmj1_core::formats::tables::skill::TokugiTable;
use playdqmj1_core::sim::BattleRules;

fn synthetic_tables() -> (Vec<u8>, Vec<u8>) {
    let mut dmg = vec![0u8; 256 * 8];
    dmg[0] = 0;
    dmg[8] = 2;
    dmg[218 * 8] = 1;
    dmg[220 * 8] = 177;

    let mut tok = vec![0u8; 256 * 40];
    tok[28..32].copy_from_slice(&0x03B1_EF61u32.to_le_bytes());
    tok[32..34].copy_from_slice(&9999u16.to_le_bytes());
    tok[34..36].copy_from_slice(&0x0003u16.to_le_bytes());
    tok[218 * 40 + 28..218 * 40 + 32].copy_from_slice(&0x0002_0810u32.to_le_bytes());
    tok[218 * 40 + 32..218 * 40 + 34].copy_from_slice(&0xFFFFu16.to_le_bytes());
    tok[220 * 40 + 28..220 * 40 + 32].copy_from_slice(&0x0002_0800u32.to_le_bytes());
    tok[220 * 40 + 32..220 * 40 + 34].copy_from_slice(&0xFFFFu16.to_le_bytes());
    (dmg, tok)
}

const VALID_FIGHT_TRACE: &str = "\
format=dqmj1-trace-v1
rom_game_code=AJRP
mode=0
turn_before=0
player_side_bit=0
enemy_side_bit=4
prng_solo_before=0x425a:0xe6352858
prng_synced_before=0x0:0x0
slot=0 side=0 species=144 level=1 hp=29/29 mp=12/12 atk=16 def=8 agi=11 wis=8 guard=0 wake=1 barrier=0 tension=0 res=0,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1
slot=4 side=1 species=1 level=1 hp=6/8 mp=0/0 atk=8 def=5 agi=10 wis=12 guard=0 wake=1 barrier=0 tension=0 res=0,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1
action actor=4 target=0 tokugi=0 crit=0 prng_before=0x425a:0xe6352858 prng_after=0x425c:0xb55c5975 outcome=hit_damage amount=3 target_hp=26 actor_mp=0 target_guard=0 target_wake=0
action actor=0 target=4 tokugi=0 crit=0 prng_before=0x42e0:0x9511e697 prng_after=0x42e2:0xfecd06d1 outcome=hit_damage amount=8 target_hp=0 actor_mp=12 target_guard=0 target_wake=0
post_turn=1
post_slot=0 hp=26 mp=12 guard=0 wake=0
post_slot=4 hp=0 mp=0 guard=0 wake=0
";

const VALID_DEFEND_TRACE: &str = "\
format=dqmj1-trace-v1
rom_game_code=AJRP
mode=0
turn_before=0
player_side_bit=0
enemy_side_bit=4
prng_solo_before=0x4091:0x14debec1
prng_synced_before=0x0:0x0
slot=0 side=0 species=144 level=1 hp=29/29 mp=12/12 atk=16 def=8 agi=11 wis=8 guard=0 wake=1 barrier=0 tension=0 res=0,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1
slot=4 side=1 species=1 level=1 hp=6/8 mp=0/0 atk=8 def=5 agi=10 wis=12 guard=0 wake=1 barrier=0 tension=0 res=0,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1
action actor=0 target=0 tokugi=218 crit=0 prng_before=0x4091:0x14debec1 prng_after=0x4091:0x14debec1 outcome=guarded amount=0 target_hp=29 actor_mp=12 target_guard=1 target_wake=1
action actor=4 target=0 tokugi=0 crit=0 prng_before=0x40bc:0x84f871e6 prng_after=0x40be:0xda93baea outcome=hit_damage amount=1 target_hp=28 actor_mp=0 target_guard=1 target_wake=0
post_turn=1
post_slot=0 hp=28 mp=12 guard=0 wake=0
post_slot=4 hp=6 mp=0 guard=0 wake=1
";

const VALID_PSYCHE_UP_TRACE: &str = "\
format=dqmj1-trace-v1
rom_game_code=AJRP
mode=0
turn_before=0
player_side_bit=0
enemy_side_bit=4
prng_solo_before=0x40a2:0x06b5028a
prng_synced_before=0x0:0x0
slot=0 side=0 species=144 level=1 hp=29/29 mp=12/12 atk=16 def=8 agi=11 wis=8 guard=0 wake=1 barrier=0 tension=0 res=0,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1
slot=4 side=1 species=1 level=1 hp=6/8 mp=0/0 atk=8 def=5 agi=10 wis=12 guard=0 wake=1 barrier=0 tension=0 res=0,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1
action actor=0 target=0 tokugi=220 crit=0 prng_before=0x40a2:0x06b5028a prng_after=0x40a2:0x06b5028a outcome=tension_up amount=1 target_hp=29 actor_mp=12 target_guard=0 target_wake=1
action actor=4 target=0 tokugi=0 crit=0 prng_before=0x40f5:0xd14547a9 prng_after=0x40f7:0x86409c6e outcome=hit_damage amount=3 target_hp=26 actor_mp=0 target_guard=0 target_wake=0
post_turn=1
post_slot=0 hp=26 mp=12 guard=0 wake=0 tension=1
post_slot=4 hp=6 mp=0 guard=0 wake=1 tension=0
";

#[test]
fn verifies_valid_attack_and_defend_traces_and_exposes_core_rev() -> Result<(), String> {
    assert_eq!(CORE_REV.len(), 40);
    let (dmg_raw, tok_raw) = synthetic_tables();
    let dmg = DamageTable::parse(&dmg_raw).map_err(|err| format!("{err}"))?;
    let tok = TokugiTable::parse(&tok_raw).map_err(|err| format!("{err}"))?;
    let rules = BattleRules::new(dmg, tok);

    let fight = parse_trace(VALID_FIGHT_TRACE)?;
    let fight_report = verify_battle_trace(&rules, &fight)?;
    assert_eq!(fight_report.actions_verified, 2);
    assert_eq!(fight_report.turn_after, 1);
    assert_ne!(fight_report.pre_digest, fight_report.post_digest);

    let defend = parse_trace(VALID_DEFEND_TRACE)?;
    let defend_report = verify_battle_trace(&rules, &defend)?;
    assert_eq!(defend_report.actions_verified, 2);
    assert_eq!(defend_report.turn_after, 1);

    let psyche = parse_trace(VALID_PSYCHE_UP_TRACE)?;
    let psyche_report = verify_battle_trace(&rules, &psyche)?;
    assert_eq!(psyche_report.actions_verified, 2);
    assert_eq!(psyche_report.turn_after, 1);
    Ok(())
}

#[test]
fn rejects_voluntary_divergences_with_field_diagnostics() -> Result<(), String> {
    let (dmg_raw, tok_raw) = synthetic_tables();
    let dmg = DamageTable::parse(&dmg_raw).map_err(|err| format!("{err}"))?;
    let tok = TokugiTable::parse(&tok_raw).map_err(|err| format!("{err}"))?;
    let rules = BattleRules::new(dmg, tok);

    let cases = [
        ("amount=3", "amount=4", "amount"),
        ("target_hp=26", "target_hp=25", "target_hp"),
        ("0x425c:0xb55c5975", "0x425c:0xb55c5974", "prng_after"),
        (
            "post_slot=0 hp=26 mp=12 guard=0",
            "post_slot=0 hp=26 mp=12 guard=1",
            "guard",
        ),
    ];
    for (needle, replacement, expected_field) in cases {
        let mutated = VALID_FIGHT_TRACE.replacen(needle, replacement, 1);
        let trace = parse_trace(&mutated)?;
        let Err(err) = verify_battle_trace(&rules, &trace) else {
            return Err(format!("expected divergence for {expected_field}"));
        };
        assert!(err.contains("divergence"), "missing divergence tag: {err}");
        assert!(
            err.contains(expected_field),
            "missing field {expected_field} in error: {err}"
        );
    }
    let bad_tension = VALID_PSYCHE_UP_TRACE.replacen("tension=1", "tension=0", 1);
    let trace = parse_trace(&bad_tension)?;
    let Err(err) = verify_battle_trace(&rules, &trace) else {
        return Err("expected divergence for tension".to_owned());
    };
    assert!(err.contains("divergence") && err.contains("tension"));
    Ok(())
}

#[test]
fn rejects_malformed_trace_inputs_without_panicking() {
    assert!(parse_trace("format=dqmj1-trace-v99\n").is_err());
    assert!(parse_trace("rom_game_code=AJRP\n").is_err());
    let dup = format!(
        "{VALID_FIGHT_TRACE}slot=0 side=0 species=144 level=1 hp=29/29 mp=12/12 atk=16 def=8 agi=11 wis=8 guard=0 wake=1 barrier=0 tension=0 res=0,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1\n"
    );
    assert!(parse_trace(&dup).is_err());
}

#[test]
fn every_action_outcome_maps_to_a_distinct_parsable_trace_outcome() -> Result<(), String> {
    use dqmj1_inspect::trace::TraceOutcome;
    use playdqmj1_core::sim::{ActionOutcome, StatKind};
    let outcomes = [
        ActionOutcome::HitDamage { amount: 1 },
        ActionOutcome::CriticalDamage { amount: 2 },
        ActionOutcome::Absorbed { amount: 3 },
        ActionOutcome::Bounced { amount: 4 },
        ActionOutcome::Immune,
        ActionOutcome::Guarded,
        ActionOutcome::TensionUp { stage: 1 },
        ActionOutcome::Healed { amount: 5 },
        ActionOutcome::CuredStatus,
        ActionOutcome::StatChanged {
            stat: StatKind::Attack,
            stage: -1,
        },
        ActionOutcome::StatChanged {
            stat: StatKind::Defense,
            stage: 1,
        },
        ActionOutcome::StatChanged {
            stat: StatKind::Agility,
            stage: 2,
        },
        ActionOutcome::StatChanged {
            stat: StatKind::Wisdom,
            stage: -2,
        },
        ActionOutcome::Evaded,
        ActionOutcome::StatusBlocked,
        ActionOutcome::PoisonTick { amount: 6 },
        ActionOutcome::ScoutAttempt {
            percent_bp: 2_500,
            succeeded: true,
        },
        ActionOutcome::ScoutAttempt {
            percent_bp: 2_500,
            succeeded: false,
        },
        ActionOutcome::SkippedDead,
    ];
    let mut names = std::collections::BTreeSet::new();
    for outcome in outcomes {
        let (mapped, _) = TraceOutcome::from_action_outcome(outcome);
        assert_eq!(TraceOutcome::parse(mapped.as_str())?, mapped);
        assert!(
            names.insert(mapped.as_str()),
            "{} mapped twice",
            mapped.as_str()
        );
    }
    assert_eq!(
        TraceOutcome::from_action_outcome(ActionOutcome::StatChanged {
            stat: StatKind::Attack,
            stage: -1
        })
        .1,
        0xFF
    );
    Ok(())
}
