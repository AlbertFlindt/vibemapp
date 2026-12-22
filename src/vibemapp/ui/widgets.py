"""Small reusable widgets."""

from __future__ import annotations

import datetime as dt

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk, Pango  # noqa: E402

from ..models import DayCount, HeatmapPeriod  # noqa: E402
from ..service import KeyboardService  # noqa: E402
from .i18n import _, ngettext  # noqa: E402


class LayerDot(Gtk.Widget):
    """A small circle filled with an Oryx layer colour."""

    __gtype_name__ = "KmlLayerDot"

    def __init__(self, color: str | None = None) -> None:
        super().__init__()
        self.set_valign(Gtk.Align.CENTER)
        self.set_halign(Gtk.Align.CENTER)
        self.add_css_class("layer-dot")
        self._rgba: Gdk.RGBA | None = None
        self.set_color(color)

    def set_color(self, color: str | None) -> None:
        rgba = Gdk.RGBA()
        self._rgba = rgba if color and rgba.parse(color) else None
        self.set_visible(self._rgba is not None)
        self.queue_draw()

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        if self._rgba is None:
            return
        w, h = self.get_width(), self.get_height()
        rect = Graphene.Rect().init(0, 0, w, h)
        rounded = Gsk.RoundedRect()
        rounded.init_from_rect(rect, min(w, h) / 2)
        snapshot.push_rounded_clip(rounded)
        snapshot.append_color(self._rgba, rect)
        snapshot.pop()
        # Let CSS draw the outline on top.
        Gtk.Widget.do_snapshot(self, snapshot)


LayerDot.set_css_name("layerdot")
LayerDot.set_accessible_role(Gtk.AccessibleRole.PRESENTATION)


class _HeatBar(Gtk.Widget):
    """Gradient swatch of the heatmap ramp (follows light/dark)."""

    __gtype_name__ = "KmlHeatBar"

    def __init__(self) -> None:
        super().__init__()
        self.set_size_request(160, 10)
        self.set_valign(Gtk.Align.CENTER)

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        from . import heat

        w, h = self.get_width(), self.get_height()
        stops_rgb = heat.ramp(Adw.StyleManager.get_default().get_dark())
        stops = []
        for i, (r, g, b) in enumerate(stops_rgb):
            color = Gdk.RGBA()
            color.red, color.green, color.blue, color.alpha = r, g, b, 1.0
            stops.append(_color_stop(i / (len(stops_rgb) - 1), color))
        rect = Graphene.Rect().init(0, 0, w, h)
        rounded = Gsk.RoundedRect()
        rounded.init_from_rect(rect, h / 2)
        snapshot.push_rounded_clip(rounded)
        snapshot.append_linear_gradient(rect, Graphene.Point().init(0, 0),
                                        Graphene.Point().init(w, 0), stops)
        snapshot.pop()


def _color_stop(offset: float, color: Gdk.RGBA) -> Gsk.ColorStop:
    stop = Gsk.ColorStop()
    stop.offset = offset
    stop.color = color
    return stop


class HeatLegend(Gtk.Box):
    """``Presses per key  1 ▕gradient▏ 1,234``"""

    __gtype_name__ = "KmlHeatLegend"

    def __init__(self) -> None:
        super().__init__()
        self.set_spacing(8)
        caption = Gtk.Label(label=_("Presses per key"))
        caption.add_css_class("dim-label")
        caption.add_css_class("caption")
        caption.set_margin_end(4)
        self._low = Gtk.Label(label="1")
        self._high = Gtk.Label(label="")
        for label in (self._low, self._high):
            label.add_css_class("caption")
            label.add_css_class("numeric")
        self.append(caption)
        self.append(self._low)
        bar = _HeatBar()
        bar.update_property([Gtk.AccessibleProperty.LABEL], [_("Colour scale")])
        self.append(bar)
        self.append(self._high)
        self._bar = bar

    def set_maximum(self, maximum: int) -> None:
        from . import heat

        self._high.set_label(heat.format_count(maximum))
        self.set_visible(maximum > 0)
        self._bar.queue_draw()


class _Chart(Gtk.Widget):
    """Base of the drawn charts. Colours come from libadwaita through invisible
    probe labels (accent, warning, foreground), so they follow the theme, dark
    mode and the accent colour."""

    __gtype_name__ = "KmlChart"

    def __init__(self) -> None:
        super().__init__()
        self._colors: dict[str, Gdk.RGBA] = {}
        self._probes: list[tuple[str, Gtk.Widget]] = []
        for name in ("accent", "warning"):
            probe = Gtk.Label()
            probe.add_css_class(name)
            probe.set_parent(self)
            probe.set_child_visible(False)
            self._probes.append((name, probe))
        style = Adw.StyleManager.get_default()
        self._style_handlers = [
            style.connect("notify::dark", self._on_style_changed),
            style.connect("notify::accent-color-rgba", self._on_style_changed),
            style.connect("notify::high-contrast", self._on_style_changed),
        ]

    # --- widget plumbing -------------------------------------------------

    def do_dispose(self) -> None:
        style = Adw.StyleManager.get_default()
        for handler in getattr(self, "_style_handlers", []):
            style.disconnect(handler)
        self._style_handlers = []
        for _name, probe in getattr(self, "_probes", []):
            probe.unparent()
        self._probes = []
        Gtk.Widget.do_dispose(self)

    def _on_style_changed(self, *_args: object) -> None:
        self._colors.clear()
        self.queue_draw()

    def do_css_changed(self, change: Gtk.CssStyleChange) -> None:
        self._colors.clear()
        Gtk.Widget.do_css_changed(self, change)

    def _color(self, name: str) -> Gdk.RGBA:
        if not self._colors:
            for probe_name, probe in self._probes:
                self._colors[probe_name] = probe.get_color()
            self._colors["fg"] = self.get_color()
        return self._colors[name]

    def _layout(self, text: str, scale: float, bold: bool = False) -> Pango.Layout:
        layout = self.create_pango_layout(text)
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_scale_new(scale))
        if bold:
            attrs.insert(Pango.attr_weight_new(Pango.Weight.SEMIBOLD))
        layout.set_attributes(attrs)
        return layout

    def _text(self, snapshot: Gtk.Snapshot, text: str, cx: float, y: float, scale: float,
              color: Gdk.RGBA, bold: bool = False) -> float:
        """Draw ``text`` centred on ``cx`` with its top at ``y``; returns its height."""
        layout = self._layout(text, scale, bold)
        width, height = layout.get_pixel_size()
        snapshot.save()
        snapshot.translate(Graphene.Point().init(round(cx - width / 2), round(y)))
        snapshot.append_layout(layout, color)
        snapshot.restore()
        return height

    def _faded(self, alpha: float) -> Gdk.RGBA:
        fg, color = self._color("fg"), Gdk.RGBA()
        color.red, color.green, color.blue, color.alpha = fg.red, fg.green, fg.blue, alpha
        return color

    @staticmethod
    def _bar(snapshot: Gtk.Snapshot, x: float, base: float, width: float, height: float,
             color: Gdk.RGBA) -> None:
        """A bar standing on ``base`` with a rounded top."""
        rect = Graphene.Rect().init(x, base - height, width, height)
        radius = min(4.0, width / 2, height)
        top, square = Graphene.Size().init(radius, radius), Graphene.Size().init(0, 0)
        rounded = Gsk.RoundedRect()
        rounded.init(rect, top, top, square, square)
        snapshot.push_rounded_clip(rounded)
        snapshot.append_color(color, rect)
        snapshot.pop()


class FingerLoadChart(_Chart):
    """Ten bars, left pinky to right pinky: each finger's share of the key presses.

    A short line across each bar marks the finger's comfortable share; bars
    above it use the warning colour. Values are always printed below the bars,
    so colour is never the only channel.
    """

    __gtype_name__ = "KmlFingerLoadChart"

    MIN_WIDTH = 260
    HEIGHT = 200
    GAP = 0.7                       # extra gap between the thumbs, in columns

    def __init__(self) -> None:
        super().__init__()
        self._loads: list[float] = [0.0] * 10
        self._capacities: list[float] = [0.0] * 10
        self._names: list[str] = [""] * 10      # full names, e.g. "Pinky"
        self._initials: list[str] = [""] * 10
        self._hands = ("", "")

    def set_data(self, loads: list[float], capacities: list[float], names: list[str],
                 initials: list[str], hands: tuple[str, str], description: str) -> None:
        """``loads`` and ``capacities`` are shares (0..1) in finger order."""
        self._loads, self._capacities = list(loads), list(capacities)
        self._names, self._initials, self._hands = list(names), list(initials), hands
        self.update_property([Gtk.AccessibleProperty.DESCRIPTION], [description])
        self.queue_draw()

    def do_measure(self, orientation: Gtk.Orientation, for_size: int) -> tuple[int, int, int, int]:
        if orientation == Gtk.Orientation.HORIZONTAL:
            return self.MIN_WIDTH, 460, -1, -1
        return self.HEIGHT, self.HEIGHT, -1, -1

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        width, height = self.get_width(), self.get_height()
        if width <= 0 or height <= 0:
            return
        fg = self._color("fg")
        dim, faint = self._faded(0.65), self._faded(0.18)

        columns = 10 + self.GAP
        column = width / columns
        # Full names when they all fit their column (they're longer in some languages).
        widest = max((self._layout(n, 0.85).get_pixel_size()[0] for n in self._names), default=0)
        names = self._names if widest <= column - 4 else self._initials
        row_h = 17
        base = height - 3 * row_h - 6                 # y of the bars' bottom edge
        room = base - 8
        scale = max(max(self._loads, default=0.0), max(self._capacities, default=0.0), 0.05) * 1.1
        bar_w = min(column * 0.62, 30)

        def column_x(i: int) -> float:
            return (i + (self.GAP if i >= 5 else 0) + 0.5) * column

        snapshot.append_color(faint, Graphene.Rect().init(0, base, width, 1))
        for i, load in enumerate(self._loads):
            cx = column_x(i)
            over = load > self._capacities[i] + 1e-9
            color = self._color("warning" if over else "accent")
            bar_h = max(2.0, load / scale * room) if load > 0 else 0.0
            if bar_h:
                self._bar(snapshot, cx - bar_w / 2, base, bar_w, bar_h, color)
            marker_y = base - self._capacities[i] / scale * room
            snapshot.append_color(
                fg, Graphene.Rect().init(cx - bar_w / 2 - 3, round(marker_y) - 1, bar_w + 6, 2))
            self._text(snapshot, _("{pct}%").format(pct=round(load * 100)), cx, base + 5, 0.85, fg,
                       bold=True)
            self._text(snapshot, names[i], cx, base + 5 + row_h, 0.85, dim)
        for group, label in enumerate(self._hands):
            first = group * 5
            cx = (column_x(first) + column_x(first + 4)) / 2
            self._text(snapshot, label, cx, base + 5 + 2 * row_h, 0.85, dim, bold=True)


FingerLoadChart.set_css_name("fingerloadchart")


def format_day(day: dt.date, pattern: str) -> str:
    """``day`` in the desktop's language (GLib's strftime patterns)."""
    return GLib.DateTime.new_local(day.year, day.month, day.day, 0, 0, 0).format(pattern) or ""


class DailyChart(_Chart):
    """Key presses per day, one bar a day, today last. A week shows each day's name and
    count; longer spans label the busiest day and a few dates. Every day's count is
    in its tooltip."""

    __gtype_name__ = "KmlDailyChart"

    MIN_WIDTH = 260
    HEIGHT = 150
    LABEL_GAP = 12                  # least space between two date labels

    def __init__(self) -> None:
        super().__init__()
        self._days: list[DayCount] = []
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self._on_query_tooltip)

    def set_days(self, days: list[DayCount]) -> None:
        self._days = list(days)
        self.update_property([Gtk.AccessibleProperty.DESCRIPTION],
                             [", ".join(day_summary(d) for d in days if d.presses)])
        self.trigger_tooltip_query()
        self.queue_draw()

    def do_measure(self, orientation: Gtk.Orientation, for_size: int) -> tuple[int, int, int, int]:
        if orientation == Gtk.Orientation.HORIZONTAL:
            return self.MIN_WIDTH, 460, -1, -1
        return self.HEIGHT, self.HEIGHT, -1, -1

    def day_at(self, x: float) -> DayCount | None:
        """The day whose column (the full height, not just the bar) is at ``x``."""
        width = self.get_width()
        if not self._days or not 0 <= x < width:
            return None
        return self._days[int(x / width * len(self._days))]

    def _on_query_tooltip(self, _widget: Gtk.Widget, x: int, _y: int, keyboard: bool,
                          tooltip: Gtk.Tooltip) -> bool:
        day = None if keyboard else self.day_at(x)
        if day is None:
            return False
        tooltip.set_text(day_summary(day))
        return True

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        width, height = self.get_width(), self.get_height()
        if width <= 0 or height <= 0 or not self._days:
            return
        from . import heat

        fg, dim, faint = self._color("fg"), self._faded(0.65), self._faded(0.18)
        row_h = 17
        base = height - row_h - 6
        room = base - row_h - 6             # the counts sit above the bars
        column = width / len(self._days)
        bar_w = max(1.0, min(column - 2, 30, column * 0.7 if column > 8 else column))
        week = len(self._days) <= 7
        maximum = max(d.presses for d in self._days)
        busiest = next(i for i, d in enumerate(self._days) if d.presses == maximum)
        snapshot.append_color(faint, Graphene.Rect().init(0, base, width, 1))

        def text(label: str, cx: float, y: float, color: Gdk.RGBA, bold: bool = False) -> None:
            half = self._layout(label, 0.85, bold).get_pixel_size()[0] / 2
            self._text(snapshot, label, min(max(cx, half), width - half), y, 0.85, color, bold)

        for i, day in enumerate(self._days):
            cx = (i + 0.5) * column
            bar_h = max(2.0, day.presses / maximum * room) if day.presses else 0.0
            if bar_h:
                self._bar(snapshot, cx - bar_w / 2, base, bar_w, bar_h, self._color("accent"))
                if week or i == busiest:
                    text(heat.compact_count(day.presses), cx, base - bar_h - row_h - 1, fg, True)
            if week:
                text(format_day(day.day, "%a"), cx, base + 5, dim)
        if not week:
            # Dates counted back from today, as many as fit.
            label_w = max(self._layout(format_day(self._days[i].day, "%-d %b"), 0.85)
                          .get_pixel_size()[0] for i in (0, -1)) + self.LABEL_GAP
            step = next((s for s in (7, 14, 28) if s * column >= label_w), len(self._days))
            for i in range(len(self._days) - 1, -1, -step):
                if i * column >= label_w / 2 or i == len(self._days) - 1:
                    text(format_day(self._days[i].day, "%-d %b"), (i + 0.5) * column, base + 5, dim)


def day_summary(day: DayCount) -> str:
    """``Monday 21 December: 1,234 key presses``."""
    from . import heat

    # Translators: a day and its count, e.g. "Monday 21 December: 1,234 key presses"
    return _("{day}: {presses}").format(
        day=format_day(day.day, "%A %-d %B"),
        presses=ngettext("{n} key press", "{n} key presses", day.presses).format(
            n=heat.format_count(day.presses)))


class DailyGroup(Adw.PreferencesGroup):
    """"Presses per Day" on the Heatmap and Insights pages: a ``DailyChart`` with the
    average in its description. ``show_days`` picks the days for a page's period."""

    __gtype_name__ = "KmlDailyGroup"

    MAX_DAYS = 90
    MIN_DAYS = 7

    def __init__(self) -> None:
        super().__init__()
        self.set_title(_("Presses per Day"))      # GtkBuilder drops constructor properties
        self.chart = DailyChart()
        for side in ("top", "bottom", "start", "end"):
            getattr(self.chart, f"set_margin_{side}")(12)
        self.chart.update_property([Gtk.AccessibleProperty.LABEL], [_("Key presses per day")])
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")
        rows.append(Gtk.ListBoxRow(activatable=False, focusable=False, child=self.chart))
        self.add(rows)

    def show_days(self, service: KeyboardService, period: HeatmapPeriod,
                  layer: int | None = None, app: str | None = None) -> None:
        """All Time shows everything up to ``MAX_DAYS``; Today and 7 Days the last week,
        since a single day has nothing to compare with."""
        days = service.get_daily_counts(None, layer, app) if period == HeatmapPeriod.ALL else []
        if len(days) < self.MIN_DAYS:
            days = service.get_daily_counts(self.MIN_DAYS, layer, app)
        days = days[-self.MAX_DAYS:]
        self.set_visible(any(d.presses for d in days))
        self.set_description(daily_description(days))
        self.chart.set_days(days)


def daily_description(days: list[DayCount]) -> str:
    from . import heat

    used = [d.presses for d in days if d.presses]
    average = heat.format_count(round(sum(used) / len(used))) if used else "0"
    return ngettext("The last {n} day. {average} on an average day, not counting days "
                    "without key presses.",
                    "The last {n} days. {average} on an average day, not counting days "
                    "without key presses.", len(days)).format(n=len(days), average=average)
