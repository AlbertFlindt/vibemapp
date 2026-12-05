"""Lighting page: the keyboard's RGB animations played on the layout, which of
them Oryx turned off, and the keys that change the lights (SPEC 4.7)."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from ..backend import lighting  # noqa: E402
from ..backend.lighting import EffectKind, EffectRenderer, EffectState  # noqa: E402
from ..models import Layout  # noqa: E402
from ..service import KeyboardService  # noqa: E402
from .controller import DeviceController  # noqa: E402
from .i18n import _, ngettext  # noqa: E402
from .keyboard_view import KeyboardView  # noqa: E402,F401  (registers the type)
from .find_animation_dialog import FindAnimationDialog  # noqa: E402
from .lighting_tracker import LightingTracker  # noqa: E402
from .resources import ui_file  # noqa: E402
from .rows import plain_text  # noqa: E402
from .rules_model import layer_label  # noqa: E402

# QMK's default mode when it's compiled in; a moving rainbow shows what the
# page is about at a glance.
DEFAULT_EFFECT = "CYCLE_LEFT_RIGHT"
FLASH_MS = 700
# The preview's share of the page height, and its key size limits in px.
PREVIEW_SHARE = 0.36
MIN_UNIT_PX = 22.0
MAX_UNIT_PX = 64.0

KIND_CAPTIONS = {
    EffectKind.STATIC: _("Still colours"),
    EffectKind.MOVING: _("Moves on its own"),
    EffectKind.RANDOM: _("Random pixels"),
    EffectKind.REACTIVE: _("Lights up as you type"),
}


def layer_led_colors(layer) -> dict[int, tuple[int, int, int]]:
    """The keys an Oryx layer colours (``KeyBinding.color``), as 0–255 RGB.
    Oryx builds paint such a layer over the animation (``set_layer_color`` in
    the exported keymap.c) and turn its uncoloured keys off."""
    out: dict[int, tuple[int, int, int]] = {}
    for key in layer.keys:
        color = key.color
        if color and len(color) == 7 and color.startswith("#"):
            try:
                out[key.index] = (int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16))
            except ValueError:
                continue
    return out


def effect_caption(state: EffectState, enabled_count: int) -> str:
    """The line under the preview: where the animation is in the cycle."""
    kind = KIND_CAPTIONS[state.effect.kind]
    if not state.enabled:
        return _("Turned off in Oryx · {kind}").format(kind=kind)
    return _("Animation {n} of {total} · {kind}").format(n=state.mode, total=enabled_count,
                                                         kind=kind)


@Gtk.Template(filename=ui_file("lighting_page.ui"))
class LightingPage(Adw.Bin):
    __gtype_name__ = "KmlLightingPage"

    window_title: Adw.WindowTitle = Gtk.Template.Child()
    stack: Gtk.Stack = Gtk.Template.Child()
    keyboard_view: KeyboardView = Gtk.Template.Child()
    effect_title: Gtk.Label = Gtk.Template.Child()
    effect_caption: Gtk.Label = Gtk.Template.Child()
    speed_scale: Gtk.Scale = Gtk.Template.Child()
    hue_scale: Gtk.Scale = Gtk.Template.Child()
    sat_scale: Gtk.Scale = Gtk.Template.Child()
    preview_group: Adw.PreferencesGroup = Gtk.Template.Child()
    follow_row: Adw.SwitchRow = Gtk.Template.Child()
    find_row: Adw.ActionRow = Gtk.Template.Child()
    effects_group: Adw.PreferencesGroup = Gtk.Template.Child()
    effects_list: Gtk.ListBox = Gtk.Template.Child()
    keys_group: Adw.PreferencesGroup = Gtk.Template.Child()
    layers_group: Adw.PreferencesGroup = Gtk.Template.Child()
    layers_list: Gtk.ListBox = Gtk.Template.Child()
    keys_list: Gtk.ListBox = Gtk.Template.Child()

    def __init__(self) -> None:
        super().__init__()
        self.service: KeyboardService | None = None
        self.controller: DeviceController | None = None
        self._handlers: list[tuple[object, int]] = []
        self._layout: Layout | None = None
        self._leds: lighting.LedLayout | None = None
        self._renderer: EffectRenderer | None = None
        self._states: tuple[EffectState, ...] = ()
        self._selected = DEFAULT_EFFECT
        self._checks: dict[str, Gtk.Image] = {}
        self._tick_id = 0
        self._now_ms = 0
        self._flash_sources: dict[int, int] = {}
        # A layer whose key colours the preview shows instead of the animation.
        self._shown_layer: int | None = None
        self._max_unit = 0.0
        self._tracker: LightingTracker | None = None
        self._own_tracker = False
        self._tracker_handler = 0
        # Set while the page itself moves the sliders or the selection to the
        # tracker's estimate, so that isn't taken as the user calibrating.
        self._syncing = False
        self._lights_off = False

        self.speed_scale.set_value(lighting.DEFAULT_SPEED)
        self.hue_scale.set_value(lighting.DEFAULT_HUE)
        self.sat_scale.set_value(lighting.DEFAULT_SAT)
        for scale in (self.speed_scale, self.hue_scale, self.sat_scale):
            scale.connect("value-changed", lambda *_a: self._on_slider_changed())
        self.follow_row.connect("notify::active", lambda *_a: self._on_follow_toggled())
        self.find_row.connect("activated", lambda *_a: self.find_animation())
        self.effects_list.connect("row-activated", self._on_effect_activated)
        self.keys_list.connect("row-activated", self._on_key_activated)
        self.layers_list.connect("row-activated", self._on_layer_activated)

        click = Gtk.GestureClick()
        click.connect("pressed", self._on_view_pressed)
        self.keyboard_view.add_controller(click)
        self.keyboard_view.connect("map", lambda *_a: self._start_ticking())
        self.keyboard_view.connect("unmap", lambda *_a: self._stop_ticking())

    def setup(self, service: KeyboardService, controller: DeviceController,
              tracker: LightingTracker | None = None) -> None:
        """``tracker`` is the application's; without one the page keeps its
        own in memory (tests)."""
        self.service = service
        self.controller = controller
        if tracker is None:
            tracker, self._own_tracker = LightingTracker(service, path=""), True
        self._tracker = tracker
        self._handlers = [
            (service, service.connect("layout-loaded", lambda *_a: self.refresh())),
            (service, service.connect("key-event", self._on_key_event)),
            (service, service.connect("layer-changed", lambda *_a: self._apply_tracked())),
            (controller, controller.connect("notify::state", lambda *_a: self.refresh())),
            (tracker, tracker.connect("changed", lambda *_a: self._apply_tracked())),
        ]
        self._syncing = True
        self.follow_row.set_active(tracker.following)
        self._syncing = False
        self.refresh()

    def teardown(self) -> None:
        for obj, handler in self._handlers:
            obj.disconnect(handler)
        self._handlers = []
        if self._own_tracker and self._tracker is not None:
            self._tracker.shutdown()
        self._tracker = None
        self._stop_ticking()
        for source in self._flash_sources.values():
            GLib.source_remove(source)
        self._flash_sources.clear()

    # --- state -----------------------------------------------------------

    def refresh(self) -> None:
        if self.service is None or self.controller is None:
            return
        layout = self.service.get_layout() if self.controller.state == "ready" else None
        device = self.service.get_connected_device()
        leds = lighting.led_layout_for(device.model if device is not None else None)
        if layout is None:
            self._set_board(None, None)
            self.stack.set_visible_child_name("no-keyboard")
            return
        self.window_title.set_subtitle(layout.title)
        if leds is None:
            self._set_board(None, None)
            self.stack.set_visible_child_name("unsupported")
            return
        self._set_board(layout, leds)
        self.stack.set_visible_child_name("lighting")

    def _set_board(self, layout: Layout | None, leds: lighting.LedLayout | None) -> None:
        if layout is self._layout and leds is self._leds:
            return
        self._layout, self._leds = layout, leds
        if layout is None or leds is None:
            self._renderer = None
            self.keyboard_view.set_led_colors(None)
            return
        self.keyboard_view.set_geometry(layout.geometry)
        self.keyboard_view.set_layer(layout.layers[0] if layout.layers else None, animate=False)
        self._states, unknown = lighting.effect_states(layout.disabled_animations)
        if self._selected not in lighting.EFFECTS_BY_NAME:
            self._selected = DEFAULT_EFFECT
        self._renderer = EffectRenderer(leds, self._selected)
        self._sync_renderer_settings()
        self._fill_effects(unknown)
        self._fill_keys(layout)
        self._fill_layers(layout)
        self._shown_layer = None
        self._show_selected()
        self._render()
        self._apply_tracked()

    def _sync_renderer_settings(self) -> None:
        if self._renderer is None:
            return
        self._renderer.speed = int(self.speed_scale.get_value())
        self._renderer.hue = int(self.hue_scale.get_value())
        self._renderer.sat = int(self.sat_scale.get_value())

    # --- following the keyboard --------------------------------------------

    @property
    def following(self) -> bool:
        return self._tracker is not None and self._tracker.following

    def _on_slider_changed(self) -> None:
        self._sync_renderer_settings()
        if self.following and not self._syncing:
            self._tracker.calibrate(hue=int(self.hue_scale.get_value()),
                                    sat=int(self.sat_scale.get_value()),
                                    speed=int(self.speed_scale.get_value()))

    def _on_follow_toggled(self) -> None:
        if self._syncing or self._tracker is None:
            return
        active = self.follow_row.get_active()
        if active and not self._tracker.calibrated and self._layout is not None:
            # Start from what the preview shows; the user corrects it from here.
            state = self._state(self._selected)
            self._tracker.following = True
            self._tracker.calibrate(mode=state.mode if state and state.enabled else None,
                                    hue=int(self.hue_scale.get_value()),
                                    sat=int(self.sat_scale.get_value()),
                                    speed=int(self.speed_scale.get_value()))
        else:
            self._tracker.following = active
        if not active:
            self._lights_off = False
            self._show_selected()
            self._render(force=True)

    def _apply_tracked(self) -> None:
        """Show what the keyboard is believed to show."""
        self._sync_preview_group()
        if not self.following or self._layout is None or self._renderer is None:
            return
        tracker = self._tracker
        state = tracker.state
        self._syncing = True
        try:
            self.speed_scale.set_value(state.speed)
            self.hue_scale.set_value(state.hue)
            self.sat_scale.set_value(state.sat)
        finally:
            self._syncing = False
        self._sync_renderer_settings()
        if not state.on:
            self._lights_off = True
            self.keyboard_view.set_led_colors({g.index: (0, 0, 0) for g in self._layout.geometry})
            self.effect_title.set_label(_("Lights Off"))
            self.effect_caption.set_label(_("Estimated from key presses · the lights toggle key "
                                            "turned them off"))
            return
        self._lights_off = False
        active = self.service.get_active_layer() if self.service is not None else 0
        layers = self._layout.layers
        if (state.layer_colors and 0 <= active < len(layers)
                and layer_led_colors(layers[active])):
            self.show_layer_colors(active)
            self.effect_caption.set_label(_("Estimated from key presses · {caption}").format(
                caption=self.effect_caption.get_label()))
            return
        name = tracker.effect_name()
        if name is None:
            self.effect_caption.set_label(_("Pick the animation the keyboard shows"))
            return
        if name != self._selected or self._shown_layer is not None:
            self.select_effect(name)
        else:
            self._show_selected()
            self._render(force=True)

    def find_animation(self) -> FindAnimationDialog | None:
        """Ask what the keyboard shows; the answer sets the estimate and
        turns Follow Keyboard on."""
        if self._layout is None or self._leds is None:
            return None
        dialog = FindAnimationDialog(self._layout, self._leds, self._states,
                                     hue=int(self.hue_scale.get_value()),
                                     sat=int(self.sat_scale.get_value()),
                                     speed=int(self.speed_scale.get_value()))
        dialog.connect("chosen", lambda _d, name: self._on_found(name))
        dialog.present(self)
        return dialog

    def _on_found(self, name: str) -> None:
        state = self._state(name)
        if self._tracker is not None and state is not None and state.enabled:
            self._tracker.calibrate(mode=state.mode,
                                    hue=int(self.hue_scale.get_value()),
                                    sat=int(self.sat_scale.get_value()),
                                    speed=int(self.speed_scale.get_value()))
            self._syncing = True
            self.follow_row.set_active(True)
            self._syncing = False
            self._tracker.following = True
        self.select_effect(name)

    def _sync_preview_group(self) -> None:
        if self.following:
            self.preview_group.set_description(
                _("Set these to what the keyboard shows; presses of its lighting keys move "
                  "them along"))
        else:
            self.preview_group.set_description(_("Only changes the preview, not the keyboard"))

    def _state(self, name: str) -> EffectState | None:
        return next((s for s in self._states if s.effect.name == name), None)

    @property
    def enabled_count(self) -> int:
        return sum(1 for s in self._states if s.enabled)

    # --- lists -----------------------------------------------------------

    @staticmethod
    def _clear(box: Gtk.ListBox) -> None:
        child = box.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            box.remove(child)
            child = next_child

    def _fill_effects(self, unknown: tuple[str, ...]) -> None:
        self._clear(self.effects_list)
        self._checks.clear()
        total = len(self._states)
        self.effects_group.set_description(
            _("{on} of {total} are on in this layout, in the order the Next Animation key "
              "steps through them").format(on=self.enabled_count, total=total))
        for state in self._states:
            row = plain_text(Adw.ActionRow(activatable=True), state.effect.title)
            row.effect_name = state.effect.name                  # type: ignore[attr-defined]
            number = Gtk.Label(label=str(state.mode) if state.mode else "–", width_chars=2)
            number.add_css_class("numeric")
            number.add_css_class("dim-label")
            row.add_prefix(number)
            subtitle = lighting.DESCRIPTIONS.get(state.effect.name) \
                or KIND_CAPTIONS[state.effect.kind]
            if not state.enabled:
                subtitle = _("Turned off in Oryx")
                row.add_css_class("dim-label")
            row.set_subtitle(subtitle)
            check = Gtk.Image(icon_name="object-select-symbolic", visible=False)
            check.update_property([Gtk.AccessibleProperty.LABEL], [_("Showing")])
            row.add_suffix(check)
            self._checks[state.effect.name] = check
            self.effects_list.append(row)
        if unknown:
            row = Adw.ActionRow(title=_("Other Animations Turned Off"), use_markup=False)
            row.set_subtitle(_("Oryx turns off animations Vibemapp doesn't know: {names}")
                             .format(names=", ".join(unknown)))
            row.add_css_class("dim-label")
            self.effects_list.append(row)

    def _fill_keys(self, layout: Layout) -> None:
        self._clear(self.keys_list)
        found = 0
        for layer in layout.layers:
            for key in layer.keys:
                does = lighting.LIGHTING_KEYCODES.get(key.tap_code or "")
                if does is None:
                    continue
                found += 1
                label = key.tap_label or key.tap_code or ""
                row = plain_text(Adw.ActionRow(activatable=True), label)
                row.set_subtitle(_("{action} · {layer}").format(
                    action=does, layer=layer_label(layer, layer.index)))
                row.key_index = key.index                         # type: ignore[attr-defined]
                row.set_tooltip_text(_("Show the key"))
                self.keys_list.append(row)
        if not found:
            empty = Adw.ActionRow(title=_("No keys change the lights"), use_markup=False)
            empty.add_css_class("dim-label")
            self.keys_list.append(empty)

    def _fill_layers(self, layout: Layout) -> None:
        self._clear(self.layers_list)
        coloured = [(layer, n) for layer in layout.layers
                    if (n := len(layer_led_colors(layer)))]
        self.layers_group.set_visible(bool(coloured))
        for layer, count in coloured:
            row = plain_text(Adw.ActionRow(activatable=True), layer_label(layer, layer.index))
            row.set_subtitle(ngettext("{n} coloured key", "{n} coloured keys", count)
                             .format(n=count))
            row.layer_index = layer.index                          # type: ignore[attr-defined]
            check = Gtk.Image(icon_name="object-select-symbolic", visible=False)
            check.update_property([Gtk.AccessibleProperty.LABEL], [_("Showing")])
            row.add_suffix(check)
            row.check = check                                      # type: ignore[attr-defined]
            self.layers_list.append(row)

    def show_layer_colors(self, index: int) -> None:
        """Preview what the keyboard shows on layer ``index``: its key colours,
        every other key off."""
        layout = self._layout
        if layout is None or not 0 <= index < len(layout.layers):
            return
        layer = layout.layers[index]
        self._shown_layer = index
        self.keyboard_view.set_layer(layer, animate=False, layers=layout.layers)
        colors = layer_led_colors(layer)
        self.keyboard_view.set_led_colors({g.index: colors.get(g.index, (0, 0, 0))
                                           for g in layout.geometry})
        self.effect_title.set_label(layer_label(layer, layer.index))
        self.effect_caption.set_label(_("Layer colours · replace the animation on this layer"))
        for name, check in self._checks.items():
            check.set_visible(False)
        self._sync_layer_checks()

    def _sync_layer_checks(self) -> None:
        child = self.layers_list.get_first_child()
        while child is not None:
            check = getattr(child, "check", None)
            if check is not None:
                check.set_visible(getattr(child, "layer_index", None) == self._shown_layer)
            child = child.get_next_sibling()

    def _on_layer_activated(self, _box: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        index = getattr(row, "layer_index", None)
        if index is not None:
            self.show_layer_colors(index)

    def _show_selected(self) -> None:
        state = self._state(self._selected)
        if state is None:
            return
        self.effect_title.set_label(state.effect.title)
        caption = effect_caption(state, self.enabled_count)
        if self.following and self._tracker.effect_name() == self._selected:
            caption = _("Estimated from key presses · {caption}").format(caption=caption)
        self.effect_caption.set_label(caption)
        for name, check in self._checks.items():
            check.set_visible(name == self._selected)

    def select_effect(self, name: str) -> None:
        if name not in lighting.EFFECTS_BY_NAME:
            return
        self._selected = name
        self._lights_off = False
        if self._shown_layer is not None and self._layout is not None:
            self._shown_layer = None
            self._sync_layer_checks()
            self.keyboard_view.set_layer(self._layout.layers[0] if self._layout.layers else None,
                                         animate=False)
        if self._renderer is not None:
            self._renderer.set_effect(name)
            self._sync_renderer_settings()
        self._show_selected()
        self._render()

    # --- events ----------------------------------------------------------

    def _on_effect_activated(self, _box: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        name = getattr(row, "effect_name", None)
        if not name:
            return
        state = self._state(name)
        if self.following and state is not None and state.enabled:
            # The user says the keyboard shows this one.
            self._tracker.calibrate(mode=state.mode)
        self.select_effect(name)

    def _on_key_activated(self, _box: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        index = getattr(row, "key_index", None)
        if index is None:
            return
        self.keyboard_view.set_key_pressed(index, True)
        old = self._flash_sources.pop(index, 0)
        if old:
            GLib.source_remove(old)

        def release() -> bool:
            self._flash_sources.pop(index, None)
            self.keyboard_view.set_key_pressed(index, False)
            return GLib.SOURCE_REMOVE

        self._flash_sources[index] = GLib.timeout_add(FLASH_MS, release)

    def _on_key_event(self, _service: KeyboardService, index: int, pressed: bool) -> None:
        if pressed and self._renderer is not None and self.keyboard_view.get_mapped():
            self._renderer.press(index, self._now_ms)

    def _on_view_pressed(self, _gesture: Gtk.GestureClick, _n: int, x: float, y: float) -> None:
        geo = self.keyboard_view.key_at(x, y)
        if geo is not None and self._renderer is not None:
            self._renderer.press(geo.index, self._now_ms)

    # --- size ------------------------------------------------------------

    def _fit_preview(self) -> None:
        """Give the preview at most PREVIEW_SHARE of the page's height, so the
        lists below stay usable on short (e.g. scaled full-screen) windows.
        Checked every frame: Adw.Bin allocates through a layout manager, so
        there's no size_allocate to hook."""
        rows = self.keyboard_view.height_units
        height = self.get_height()
        if rows <= 0 or height <= 0:
            return
        unit = max(MIN_UNIT_PX, min(MAX_UNIT_PX, height * PREVIEW_SHARE / rows))
        if abs(unit - self._max_unit) >= 1:
            self._max_unit = unit
            self.keyboard_view.set_max_unit(unit)

    # --- animation -------------------------------------------------------

    def _start_ticking(self) -> None:
        if not self._tick_id:
            self._tick_id = self.keyboard_view.add_tick_callback(self._on_tick)

    def _stop_ticking(self) -> None:
        if self._tick_id:
            self.keyboard_view.remove_tick_callback(self._tick_id)
            self._tick_id = 0

    def _on_tick(self, _widget: Gtk.Widget, clock) -> bool:
        self._now_ms = clock.get_frame_time() // 1000
        self._fit_preview()
        self._render()
        return GLib.SOURCE_CONTINUE

    def _render(self, force: bool = False) -> None:
        if self._renderer is None or self._shown_layer is not None or self._lights_off:
            return
        if self._renderer.advance(self._now_ms) or force:
            self.keyboard_view.set_led_colors(self._renderer.key_colors())
