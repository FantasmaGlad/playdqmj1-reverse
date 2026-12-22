from __future__ import annotations

from typing import NamedTuple

from harness.arm.machine import RETURN, RETURN_ONE, Machine


class Silenced(NamedTuple):
    address: int
    reason: str
    answer: tuple[int, ...] = RETURN


BATTLE = (
    Silenced(0x020361E4, "names a fighter in the battle message, reads unloaded text"),
    Silenced(0x02036304, "names the acting side in the battle message, reads unloaded text"),
    Silenced(0x02035D04, "opens a battle message, writes to an unloaded window"),
    Silenced(0x02043D40, "copies a skill name to the battle message, reads unloaded text"),
    Silenced(0x02042550, "plays a sound effect, reads the unloaded sound archive"),
    Silenced(0x020425CC, "plays a sound stream, reads the unloaded sound archive"),
    Silenced(0x021C7DC4, "starts the visual effect of a skill, reads unloaded effect records"),
    Silenced(0x021C39B8, "moves the camera and the models, writes to an unloaded scene"),
    Silenced(0x021C81C0, "starts the fall of a model, waits for an animation that never runs"),
    Silenced(0x021C80AC, "starts a stand-alone effect, waits for an animation that never runs"),
    Silenced(0x02212520, "clears the tiles of the status panels, over half of the run time of a turn"),
    Silenced(0x022134AC, "draws the status panels, writes to unmapped video memory"),
    Silenced(0x021C9B1C, "tells whether the models are idle, none is loaded", RETURN_ONE),
)
FIELD = (
    Silenced(0x0203BA78, "reads the enemy sheets from the cartridge, which are already in memory"),
    Silenced(0x0204BB50, "draws the skill screen, walks an unloaded window without end"),
    Silenced(0x02052700, "draws the skill screen, writes to an unloaded window"),
    Silenced(0x02052B94, "draws the skill screen, walks an unloaded window without end"),
)


def silence(machine: Machine, functions: tuple[Silenced, ...]) -> None:
    for function in functions:
        machine.write_words(function.address, function.answer)
