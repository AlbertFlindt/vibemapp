"""Find the animation a keyboard shows by asking what it looks like (SPEC 4.7.2).
Pure, no GTK.

Each effect gets a few traits a person can see on the keyboard. ``rest``,
``reacts`` and ``colours`` are what the ported renderer does (a test renders
every effect and checks them); ``pattern`` and ``reaction`` describe the shape
of the motion and are read from each effect's formula.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

from ._i18n import _

# rest: what the lights do while nobody types
STILL, MOVING, DARK = "still", "moving", "dark"
# colours: in one frame
ONE, SEVERAL = "one", "several"
# pattern (moving effects): how they move
TOGETHER, WAVES, CENTRE, SPIN, SCATTERED = "together", "waves", "centre", "spin", "scattered"
# reaction (effects that react): what a key press lights
KEY, CROSS, SPREAD = "key", "cross", "spread"


@dataclass(frozen=True)
class Traits:
    rest: str
    reacts: bool
    colours: str
    pattern: str | None = None      # moving effects only
    reaction: str | None = None     # effects that react only


def _t(rest: str, colours: str, pattern: str | None = None,
       reaction: str | None = None) -> Traits:
    return Traits(rest, reaction is not None, colours, pattern, reaction)


TRAITS: dict[str, Traits] = {
    "SOLID_COLOR": _t(STILL, ONE),
    "ALPHAS_MODS": _t(STILL, SEVERAL),
    "GRADIENT_UP_DOWN": _t(STILL, SEVERAL),
    "GRADIENT_LEFT_RIGHT": _t(STILL, SEVERAL),
    "BREATHING": _t(MOVING, ONE, TOGETHER),
    "BAND_SAT": _t(MOVING, ONE, WAVES),
    "BAND_VAL": _t(MOVING, ONE, WAVES),
    "BAND_PINWHEEL_SAT": _t(MOVING, ONE, SPIN),
    "BAND_PINWHEEL_VAL": _t(MOVING, ONE, SPIN),
    "BAND_SPIRAL_SAT": _t(MOVING, ONE, SPIN),
    "BAND_SPIRAL_VAL": _t(MOVING, ONE, SPIN),
    "CYCLE_ALL": _t(MOVING, ONE, TOGETHER),
    "CYCLE_LEFT_RIGHT": _t(MOVING, SEVERAL, WAVES),
    "CYCLE_UP_DOWN": _t(MOVING, SEVERAL, WAVES),
    "RAINBOW_MOVING_CHEVRON": _t(MOVING, SEVERAL, WAVES),
    "CYCLE_OUT_IN": _t(MOVING, SEVERAL, CENTRE),
    "CYCLE_OUT_IN_DUAL": _t(MOVING, SEVERAL, CENTRE),
    "CYCLE_PINWHEEL": _t(MOVING, SEVERAL, SPIN),
    "CYCLE_SPIRAL": _t(MOVING, SEVERAL, SPIN),
    "DUAL_BEACON": _t(MOVING, SEVERAL, SPIN),
    "RAINBOW_BEACON": _t(MOVING, SEVERAL, SPIN),
    "RAINBOW_PINWHEELS": _t(MOVING, SEVERAL, SPIN),
    "FLOWER_BLOOMING": _t(MOVING, SEVERAL, WAVES),
    "RAINDROPS": _t(MOVING, SEVERAL, SCATTERED),
    "JELLYBEAN_RAINDROPS": _t(MOVING, SEVERAL, SCATTERED),
    "HUE_BREATHING": _t(MOVING, ONE, TOGETHER),
    "HUE_PENDULUM": _t(MOVING, ONE, WAVES),
    "HUE_WAVE": _t(MOVING, ONE, WAVES),
    "PIXEL_RAIN": _t(MOVING, SEVERAL, SCATTERED),
    "PIXEL_FLOW": _t(MOVING, SEVERAL, SCATTERED),
    "PIXEL_FRACTAL": _t(MOVING, ONE, SCATTERED),
    # Blue to red as keys warm up: several colours once you've typed a while.
    "TYPING_HEATMAP": _t(DARK, SEVERAL, reaction=KEY),
    "DIGITAL_RAIN": _t(MOVING, ONE, SCATTERED),
    "SOLID_REACTIVE_SIMPLE": _t(DARK, ONE, reaction=KEY),
    "SOLID_REACTIVE": _t(STILL, ONE, reaction=KEY),
    "SOLID_REACTIVE_WIDE": _t(DARK, ONE, reaction=SPREAD),
    "SOLID_REACTIVE_MULTIWIDE": _t(DARK, ONE, reaction=SPREAD),
    "SOLID_REACTIVE_CROSS": _t(DARK, ONE, reaction=CROSS),
    "SOLID_REACTIVE_MULTICROSS": _t(DARK, ONE, reaction=CROSS),
    "SOLID_REACTIVE_NEXUS": _t(DARK, ONE, reaction=CROSS),
    "SOLID_REACTIVE_MULTINEXUS": _t(DARK, ONE, reaction=CROSS),
    "SPLASH": _t(DARK, SEVERAL, reaction=SPREAD),
    "MULTISPLASH": _t(DARK, SEVERAL, reaction=SPREAD),
    "SOLID_SPLASH": _t(DARK, ONE, reaction=SPREAD),
    "SOLID_MULTISPLASH": _t(DARK, ONE, reaction=SPREAD),
    "STARLIGHT": _t(MOVING, ONE, SCATTERED),
    "STARLIGHT_DUAL_SAT": _t(MOVING, ONE, SCATTERED),
    "STARLIGHT_DUAL_HUE": _t(MOVING, ONE, SCATTERED),
    # Each LED pulses a little later than the one before it, in LED order (row
    # by row), so the pulse rolls across the keyboard.
    "RIVERFLOW": _t(MOVING, ONE, WAVES),
    # Dark unless Oryx is connected and sending colours.
    "ORYX_WEBHID": _t(DARK, ONE),
}


@dataclass(frozen=True)
class Question:
    key: str                                  # Traits field
    prompt: str
    answers: tuple[tuple[object, str], ...]   # (trait value, label)


QUESTIONS: tuple[Question, ...] = (
    Question("rest", _("When you aren't typing, the lights…"), (
        (STILL, _("Stay still")),
        (MOVING, _("Move or change on their own")),
        (DARK, _("Are off")),
    )),
    Question("reacts", _("Do the lights change when you press a key?"), (
        (True, _("Yes")),
        (False, _("No")),
    )),
    Question("colours", _("How many colours do you see at once?"), (
        (ONE, _("One colour, maybe in shades")),
        (SEVERAL, _("Several colours")),
    )),
    Question("pattern", _("How do they move?"), (
        (TOGETHER, _("The whole keyboard at once")),
        (WAVES, _("In waves across the keyboard")),
        (CENTRE, _("Out from or in to the middle")),
        (SPIN, _("Round, like a pinwheel")),
        (SCATTERED, _("Here and there, at random")),
    )),
    Question("reaction", _("What lights up when you press a key?"), (
        (KEY, _("Only that key")),
        (CROSS, _("Lines through it, like a cross")),
        (SPREAD, _("A ring that spreads out")),
    )),
)

# Few enough to compare side by side.
SHOW_AT = 6


def answers_for(question: Question, candidates: Iterable[str]) -> list[tuple[object, str]]:
    """The answers that keep at least one candidate, in the question's order."""
    present = {getattr(TRAITS[name], question.key) for name in candidates}
    return [(value, label) for value, label in question.answers if value in present]


def next_question(candidates: Sequence[str], asked: Iterable[str]) -> Question | None:
    """The first question not yet asked that splits ``candidates``, or None
    when none does (or they're few enough to show)."""
    if len(candidates) <= 1:
        return None
    done = set(asked)
    for question in QUESTIONS:
        if question.key not in done and len(answers_for(question, candidates)) >= 2:
            return question
    return None


def narrow(candidates: Iterable[str], question: Question, value: object) -> list[str]:
    return [name for name in candidates if getattr(TRAITS[name], question.key) == value]
