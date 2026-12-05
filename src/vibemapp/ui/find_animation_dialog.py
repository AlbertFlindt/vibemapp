"""Find the Animation: questions about what the keyboard shows narrow the
enabled effects down to a few, played side by side (SPEC 4.7.2)."""

from __future__ import annotations

import random

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, GObject, Gtk  # noqa: E402

from ..backend import lighting  # noqa: E402
from ..backend import lighting_finder as finder  # noqa: E402
from ..backend.lighting import EffectRenderer, EffectState, LedLayout  # noqa: E402
from ..models import Layout  # noqa: E402
from .i18n import _, ngettext  # noqa: E402
from .keyboard_view import KeyboardView  # noqa: E402

PREVIEW_SIZE = (240, 90)
# The previews press a random key this often, so reactive effects show.
PRESS_EVERY_MS = 900
# More candidates than this are listed by name, not played.
MAX_PREVIEWS = 12


class FindAnimationDialog(Adw.Dialog):
    __gtype_name__ = "KmlFindAnimationDialog"
    __gsignals__ = {
        # The user picked this effect (QMK name) as the one the keyboard shows.
        "chosen": (GObject.SignalFlags.RUN_LAST, None, (str,)),
    }

    def __init__(self, layout: Layout, leds: LedLayout, states: tuple[EffectState, ...],
                 hue: int = lighting.DEFAULT_HUE, sat: int = lighting.DEFAULT_SAT,
                 speed: int = lighting.DEFAULT_SPEED) -> None:
        super().__init__(title=_("Find the Animation"), content_width=720,
                         content_height=640)
        self._layout, self._leds = layout, leds
        self._settings = (hue, sat, speed)
        self._all = [s.effect.name for s in states if s.enabled]
        self._modes = {s.effect.name: s.mode for s in states if s.enabled}
        self._candidates: list[str] = []
        self._asked: list[str] = []
        self._question: finder.Question | None = None
        self._previews: list[tuple[KeyboardView, EffectRenderer]] = []
        self._rng = random.Random()
        self._next_press = 0
        self._tick_id = 0

        restart = Gtk.Button(label=_("_Start Over"), use_underline=True)
        restart.connect("clicked", lambda *_a: self.restart())
        header = Adw.HeaderBar()
        header.pack_start(restart)
        self.restart_button = restart

        self.count_label = Gtk.Label(wrap=True, xalign=0)
        self.count_label.add_css_class("dim-label")
        self.question_group = Adw.PreferencesGroup()
        self.question_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.question_list.add_css_class("boxed-list")
        self.question_list.connect("row-activated", self._on_answer)
        self.question_group.add(self.question_list)

        self.results_group = Adw.PreferencesGroup(title=_("Which One Is It?"))
        self.results_box = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE,
                                       homogeneous=True, max_children_per_line=2,
                                       min_children_per_line=1, column_spacing=12,
                                       row_spacing=12)
        self.results_group.add(self.results_box)
        self.results_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.results_list.add_css_class("boxed-list")
        self.results_list.connect("row-activated", self._on_result_row)
        self.results_group.add(self.results_list)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18,
                      margin_top=12, margin_bottom=24, margin_start=18, margin_end=18)
        intro = Gtk.Label(label=_("Look at the keyboard and answer what you see. "
                                  "Animations turned off in Oryx are left out."),
                          wrap=True, xalign=0)
        box.append(intro)
        box.append(self.count_label)
        box.append(self.question_group)
        box.append(self.results_group)
        clamp = Adw.Clamp(maximum_size=640, child=box)
        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                      vexpand=True, child=clamp)
        view = Adw.ToolbarView(content=scrolled)
        view.add_top_bar(header)
        self.set_child(view)
        self.connect("closed", lambda *_a: self._stop())
        self.restart()

    # --- questions ---------------------------------------------------------

    def restart(self) -> None:
        self._candidates = list(self._all)
        self._asked = []
        self._advance()

    def answer(self, value: object) -> None:
        """Answer the current question; ``None`` is "Not Sure"."""
        question = self._question
        if question is None:
            return
        self._asked.append(question.key)
        if value is not None:
            self._candidates = finder.narrow(self._candidates, question, value)
        self._advance()

    @property
    def candidates(self) -> list[str]:
        return list(self._candidates)

    @property
    def question(self) -> finder.Question | None:
        return self._question

    def _advance(self) -> None:
        # With few enough left the previews show too, and questions that still
        # split them stay up.
        question = finder.next_question(self._candidates, self._asked)
        self._question = question
        self.restart_button.set_sensitive(bool(self._asked))
        self.count_label.set_label(ngettext(
            "{n} animation matches", "{n} animations match",
            len(self._candidates)).format(n=len(self._candidates)))
        self._fill_question()
        if question is None or len(self._candidates) <= finder.SHOW_AT:
            self._fill_results()
        else:
            self._clear_results()
            self.results_group.set_visible(False)

    def _fill_question(self) -> None:
        while (row := self.question_list.get_first_child()) is not None:
            self.question_list.remove(row)
        question = self._question
        self.question_group.set_visible(question is not None)
        if question is None:
            return
        self.question_group.set_title(question.prompt)
        answers = finder.answers_for(question, self._candidates)
        for value, label in answers + [(None, _("Not Sure"))]:
            row = Adw.ActionRow(title=label, activatable=True)
            row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
            row.answer_value = value
            if value is not None:
                n = len(finder.narrow(self._candidates, question, value))
                row.set_subtitle(ngettext("{n} animation", "{n} animations", n).format(n=n))
            self.question_list.append(row)

    def _on_answer(self, _box: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        self.answer(getattr(row, "answer_value", None))

    # --- results -----------------------------------------------------------

    def _clear_results(self) -> None:
        self._stop()
        self._previews = []
        while (child := self.results_box.get_first_child()) is not None:
            self.results_box.remove(child)
        while (row := self.results_list.get_first_child()) is not None:
            self.results_list.remove(row)

    def _fill_results(self) -> None:
        self._clear_results()
        names = self._candidates
        self.results_group.set_visible(bool(names))
        self.results_group.set_description(
            _("Nothing matches. Start over and try other answers") if not names else None)
        played = len(names) <= MAX_PREVIEWS
        self.results_box.set_visible(played)
        self.results_list.set_visible(not played)
        for name in names:
            effect = lighting.EFFECTS_BY_NAME[name]
            if played:
                self.results_box.append(self._card(effect))
            else:
                row = Adw.ActionRow(title=effect.title, activatable=True,
                                    subtitle=lighting.DESCRIPTIONS.get(name, ""))
                row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
                row.effect_name = name
                self.results_list.append(row)
        if played and names:
            self._tick_id = self.results_box.add_tick_callback(self._on_tick)

    def _card(self, effect: lighting.Effect) -> Gtk.Widget:
        view = KeyboardView()
        view.set_geometry(self._layout.geometry)
        view.set_layer(None, animate=False)
        view.set_fixed_size(*PREVIEW_SIZE)
        view.set_halign(Gtk.Align.CENTER)
        renderer = EffectRenderer(self._leds, effect.name, random.Random(7))
        renderer.hue, renderer.sat, renderer.speed = self._settings
        self._previews.append((view, renderer))
        title = Gtk.Label(label=effect.title, wrap=True)
        title.add_css_class("heading")
        mode = Gtk.Label(label=_("Animation {n}").format(n=self._modes.get(effect.name)))
        mode.add_css_class("dim-label")
        mode.add_css_class("caption")
        pick = Gtk.Button(label=_("This One"), halign=Gtk.Align.CENTER)
        pick.add_css_class("pill")
        pick.connect("clicked", lambda *_a, n=effect.name: self.choose(n))
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                       margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        for child in (view, title, mode, pick):
            card.append(child)
        frame = Gtk.Box()
        frame.add_css_class("card")
        frame.append(card)
        return frame

    def _on_result_row(self, _box: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        name = getattr(row, "effect_name", None)
        if name:
            self.choose(name)

    def choose(self, name: str) -> None:
        self.emit("chosen", name)
        if self.get_parent() is not None:
            self.close()

    # --- animation ---------------------------------------------------------

    def _on_tick(self, _widget: Gtk.Widget, clock) -> bool:
        now = clock.get_frame_time() // 1000
        press = now >= self._next_press
        if press:
            self._next_press = now + PRESS_EVERY_MS
            key = self._rng.choice(self._layout.geometry).index
        for view, renderer in self._previews:
            if press:
                renderer.press(key, now)
            if renderer.advance(now):
                view.set_led_colors(renderer.key_colors())
        return GLib.SOURCE_CONTINUE

    def _stop(self) -> None:
        if self._tick_id:
            self.results_box.remove_tick_callback(self._tick_id)
            self._tick_id = 0
