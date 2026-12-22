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
    Silenced(0x022134AC, "draws the status panels, writes to unmapped video memory"),
    Silenced(0x021C9B1C, "tells whether the models are idle, none is loaded", RETURN_ONE),
)
FIELD = (
    Silenced(0x0203BA78, "marks a species as seen in the library of the save"),
    Silenced(0x0203BAB4, "marks a species as owned in the library of the save"),
    Silenced(0x0204BB50, "redraws the skill screen, writes to an unloaded window"),
    Silenced(0x0204B118, "redraws the skill screen, writes to an unloaded window"),
    Silenced(0x02052700, "redraws the skill screen, writes to an unloaded window"),
    Silenced(0x02052B94, "redraws the skill screen, writes to an unloaded window"),
)


def silence(machine: Machine, functions: tuple[Silenced, ...]) -> None:
    for function in functions:
        machine.write_words(function.address, function.answer)
