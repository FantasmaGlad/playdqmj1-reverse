use playdqmj1_core::sim::{ActionOutcome, StatKind};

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
    StatChanged(StatKind),
    Evaded,
    StatusBlocked,
    PoisonTick,
    ScoutSucceeded,
    ScoutFailed,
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
            "stat_changed_attack" => Ok(Self::StatChanged(StatKind::Attack)),
            "stat_changed_defense" => Ok(Self::StatChanged(StatKind::Defense)),
            "stat_changed_agility" => Ok(Self::StatChanged(StatKind::Agility)),
            "stat_changed_wisdom" => Ok(Self::StatChanged(StatKind::Wisdom)),
            "evaded" => Ok(Self::Evaded),
            "status_blocked" => Ok(Self::StatusBlocked),
            "poison_tick" => Ok(Self::PoisonTick),
            "scout_succeeded" => Ok(Self::ScoutSucceeded),
            "scout_failed" => Ok(Self::ScoutFailed),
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
            ActionOutcome::StatChanged { stat, stage } => {
                (Self::StatChanged(stat), stage.cast_unsigned() as u16)
            }
            ActionOutcome::Evaded => (Self::Evaded, 0),
            ActionOutcome::StatusBlocked => (Self::StatusBlocked, 0),
            ActionOutcome::PoisonTick { amount } => (Self::PoisonTick, amount),
            ActionOutcome::ScoutAttempt {
                percent_bp,
                succeeded: true,
            } => (Self::ScoutSucceeded, percent_bp),
            ActionOutcome::ScoutAttempt {
                percent_bp,
                succeeded: false,
            } => (Self::ScoutFailed, percent_bp),
            ActionOutcome::SkippedDead => (Self::SkippedDead, 0),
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
            Self::StatChanged(StatKind::Attack) => "stat_changed_attack",
            Self::StatChanged(StatKind::Defense) => "stat_changed_defense",
            Self::StatChanged(StatKind::Agility) => "stat_changed_agility",
            Self::StatChanged(StatKind::Wisdom) => "stat_changed_wisdom",
            Self::Evaded => "evaded",
            Self::StatusBlocked => "status_blocked",
            Self::PoisonTick => "poison_tick",
            Self::ScoutSucceeded => "scout_succeeded",
            Self::ScoutFailed => "scout_failed",
            Self::SkippedDead => "skipped_dead",
        }
    }
}
