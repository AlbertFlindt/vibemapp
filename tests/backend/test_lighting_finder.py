from __future__ import annotations

import colorsys
import random
import unittest

from vibemapp.backend import lighting
from vibemapp.backend import lighting_finder as finder
from vibemapp.models import KeyboardModel

FRAME = lighting.FRAME_MS


def run(effect: str, model: KeyboardModel, presses=(), until: int = 3000) -> list[list]:
    """Frames of ``effect``; ``presses`` are (time, key index)."""
    r = lighting.EffectRenderer(lighting.LED_LAYOUTS[model], effect, random.Random(3))
    todo = sorted(presses)
    frames = []
    for t in range(0, until, FRAME):
        while todo and todo[0][0] <= t:
            r.press(todo.pop(0)[1], t)
        r.advance(t)
        frames.append(list(r.colors))
    return frames


def hue_spread(frames) -> float:
    spread = 0.0
    for frame in frames:
        hues = []
        for c in frame:
            h, s, v = colorsys.rgb_to_hsv(*(x / 255 for x in c))
            if v > 0.15 and s > 0.35:
                hues.append(h)
        for a in hues:
            for b in hues:
                spread = max(spread, min(abs(a - b), 1 - abs(a - b)))
    return spread


class TraitTests(unittest.TestCase):
    def test_every_effect_has_traits(self) -> None:
        self.assertEqual(set(finder.TRAITS), set(lighting.EFFECTS_BY_NAME))
        for name, traits in finder.TRAITS.items():
            self.assertEqual(traits.pattern is not None, traits.rest == finder.MOVING, name)
            self.assertEqual(traits.reaction is not None, traits.reacts, name)

    def test_traits_match_the_renderer(self) -> None:
        # Typing on many keys, one of them over and over (the heatmap's red).
        typing = [(t, (t // 130 * 7) % 40 if t % 260 else 20) for t in range(0, 2600, 130)]
        for model in (KeyboardModel.VOYAGER, KeyboardModel.MOONLANDER):
            for name, traits in finder.TRAITS.items():
                with self.subTest(model=model, effect=name):
                    rest = run(name, model)[40:]
                    if all(max(c) == 0 for f in rest for c in f):
                        seen = finder.DARK
                    elif all(f == rest[0] for f in rest):
                        seen = finder.STILL
                    else:
                        seen = finder.MOVING
                    self.assertEqual(seen, traits.rest)
                    pressed = run(name, model, [(1014, 20)], until=1600)
                    plain = run(name, model, until=1600)
                    self.assertEqual(pressed[45:] != plain[45:], traits.reacts)
                    frames = run(name, model, typing, 2600) if seen == finder.DARK else rest
                    colours = finder.SEVERAL if hue_spread(frames) >= 0.15 else finder.ONE
                    self.assertEqual(colours, traits.colours)


class QuestionTests(unittest.TestCase):
    def test_first_question_is_rest(self) -> None:
        names = list(finder.TRAITS)
        question = finder.next_question(names, ())
        self.assertEqual(question.key, "rest")
        self.assertEqual(len(finder.answers_for(question, names)), 3)

    def test_questions_skip_what_does_not_split(self) -> None:
        names = finder.narrow(finder.TRAITS, finder.QUESTIONS[0], finder.STILL)
        self.assertEqual(set(names), {"SOLID_COLOR", "ALPHAS_MODS", "GRADIENT_UP_DOWN",
                                      "GRADIENT_LEFT_RIGHT", "SOLID_REACTIVE"})
        question = finder.next_question(names, ["rest"])
        self.assertEqual(question.key, "reacts")
        names = finder.narrow(names, question, False)
        question = finder.next_question(names, ["rest", "reacts"])
        self.assertEqual(question.key, "colours")
        self.assertEqual(finder.narrow(names, question, finder.ONE), ["SOLID_COLOR"])

    def test_riverflow_is_a_wave(self) -> None:
        names, asked = list(finder.TRAITS), []
        answers = {"rest": finder.MOVING, "colours": finder.ONE, "pattern": finder.WAVES}
        while (q := finder.next_question(names, asked)) is not None:
            asked.append(q.key)
            names = finder.narrow(names, q, answers[q.key])
        self.assertIn("RIVERFLOW", names)

    def test_every_effect_can_be_reached(self) -> None:
        """Answering truthfully leaves at most SHOW_AT candidates."""
        for name, traits in finder.TRAITS.items():
            names, asked = list(finder.TRAITS), []
            while (q := finder.next_question(names, asked)) is not None:
                asked.append(q.key)
                names = finder.narrow(names, q, getattr(traits, q.key))
            self.assertIn(name, names)
            self.assertLessEqual(len(names), finder.SHOW_AT, (name, names))


if __name__ == "__main__":
    unittest.main()
