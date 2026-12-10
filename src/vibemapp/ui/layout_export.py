"""Export the layout, every layer, as SVG, PNG or PDF (SPEC 4.1.2).

The boards are drawn by a ``KeyboardView`` that is never shown, with a fixed
light palette so a cheat sheet prints the same whatever the desktop's style.
The whole page is one GtkSnapshot render node, drawn to a cairo surface: SVG
and PDF stay vector, PNG is rendered at twice the size.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_foreign("cairo")
import cairo  # noqa: E402
from gi.repository import Gdk, Graphene, Gsk, Gtk, Pango  # noqa: E402

from ..models import Layer, Layout  # noqa: E402
from .keyboard_view import KeyboardView  # noqa: E402
from .overlay_state import geometry_bounds  # noqa: E402
from .rules_model import layer_label  # noqa: E402

FORMATS = ("pdf", "png", "svg")
MIME_TYPES = {"pdf": "application/pdf", "png": "image/png", "svg": "image/svg+xml"}

UNIT = 56.0          # px (pt in a PDF) per key unit
MARGIN = 36.0
TITLE_PX = 22
HEADING_PX = 15
DOT = 12.0
GAP = 12.0           # heading → board
SECTION_GAP = 32.0   # board → next heading
PNG_SCALE = 2

# Libadwaita's light colours, by KeyboardView probe name.
PAPER = {
    "fg": "rgba(0, 0, 6, 0.8)",
    "key": "#ffffff",
    "border": "rgba(0, 0, 6, 0.2)",
    "dash": "rgba(0, 0, 6, 0.4)",
    "shade": "rgba(0, 0, 0, 0)",
    "accent-bg": "#3584e4",
    "accent-fg": "#ffffff",
    "overlay-fg": "rgba(0, 0, 6, 0.8)",
    "overlay-halo": "rgba(0, 0, 0, 0)",
    "success": "#2ec27e",
    "error": "#e01b24",
}
BACKGROUND = "#fafafb"


def _rgba(spec: str) -> Gdk.RGBA:
    color = Gdk.RGBA()
    color.parse(spec)
    return color


def format_for_path(path: str) -> str | None:
    """The export format a file name asks for, from its extension."""
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    return ext if ext in FORMATS else None


class LayoutExporter:
    def __init__(self, layout: Layout) -> None:
        self.layout = layout
        self.view = KeyboardView()
        self.view.set_palette({k: _rgba(v) for k, v in PAPER.items()}, dark=False)
        self.view.set_geometry(layout.geometry)
        x0, y0, x1, y1 = geometry_bounds(layout.geometry) if layout.geometry else (0, 0, 1, 1)
        self.board_w = max(x1 - x0, 1.0) * UNIT
        self.board_h = max(y1 - y0, 1.0) * UNIT
        self.width = self.board_w + 2 * MARGIN
        self.fg = _rgba(PAPER["fg"])

    def close(self) -> None:
        self.view.run_dispose()

    # --- text ------------------------------------------------------------

    def _layout(self, text: str, px: int, bold: bool) -> Pango.Layout:
        layout = self.view.create_pango_layout(text)
        desc = (self.view.get_pango_context().get_font_description()
                or Pango.FontDescription()).copy()
        desc.set_absolute_size(px * Pango.SCALE)
        desc.set_weight(Pango.Weight.BOLD if bold else Pango.Weight.SEMIBOLD)
        layout.set_font_description(desc)
        layout.set_width(int(self.board_w * Pango.SCALE))
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        return layout

    def _text(self, snapshot: Gtk.Snapshot, text: str, px: int, bold: bool,
              x: float, y: float) -> float:
        """Draw at (x, y), return the height used."""
        layout = self._layout(text, px, bold)
        snapshot.save()
        snapshot.translate(Graphene.Point().init(x, y))
        snapshot.append_layout(layout, self.fg)
        snapshot.restore()
        return float(layout.get_pixel_size()[1])

    # --- pages -----------------------------------------------------------

    def title_height(self) -> float:
        return float(self._layout(self.layout.title or " ", TITLE_PX, True).get_pixel_size()[1])

    def section_height(self) -> float:
        heading = self._layout("Ag", HEADING_PX, False).get_pixel_size()[1]
        return max(heading, DOT) + GAP + self.board_h

    def _section(self, snapshot: Gtk.Snapshot, layer: Layer, y: float) -> float:
        heading_h = float(self._layout("Ag", HEADING_PX, False).get_pixel_size()[1])
        row_h = max(heading_h, DOT)
        text_x = MARGIN
        if layer.color:
            dot = Graphene.Rect().init(MARGIN, y + (row_h - DOT) / 2, DOT, DOT)
            rounded = Gsk.RoundedRect()
            rounded.init_from_rect(dot, DOT / 2)
            snapshot.push_rounded_clip(rounded)
            snapshot.append_color(_rgba(layer.color), dot)
            snapshot.pop()
            text_x += DOT + 8
        self._text(snapshot, layer_label(layer, layer.index), HEADING_PX, False,
                   text_x, y + (row_h - heading_h) / 2)
        y += row_h + GAP
        self.view.set_layer(layer, animate=False, layers=self.layout.layers)
        snapshot.save()
        snapshot.translate(Graphene.Point().init(MARGIN, y))
        self.view.draw(snapshot, self.board_w, self.board_h)
        snapshot.restore()
        return y + self.board_h

    def page(self, layers: tuple[Layer, ...]) -> tuple[Gsk.RenderNode | None, float, float]:
        """Title and ``layers`` stacked: (node, width, height)."""
        height = (2 * MARGIN + self.title_height() + SECTION_GAP
                  + len(layers) * self.section_height()
                  + max(len(layers) - 1, 0) * SECTION_GAP)
        snapshot = Gtk.Snapshot()
        snapshot.append_color(_rgba(BACKGROUND),
                              Graphene.Rect().init(0, 0, self.width, height))
        y = MARGIN + self._text(snapshot, self.layout.title, TITLE_PX, True, MARGIN, MARGIN)
        for layer in layers:
            y = self._section(snapshot, layer, y + SECTION_GAP)
        return snapshot.to_node(), self.width, height

    # --- files -----------------------------------------------------------

    def export(self, path: str, fmt: str) -> None:
        """Write ``path``: SVG and PNG hold every layer, a PDF has a page each."""
        if fmt not in FORMATS:
            raise ValueError(fmt)
        layers = self.layout.layers
        if fmt == "pdf":
            surface = cairo.PDFSurface(path, self.width, 1)
            surface.restrict_to_version(cairo.PDF_VERSION_1_4)   # plain, readable page tree
            surface.set_metadata(cairo.PDFMetadata.TITLE, self.layout.title)
            cr = cairo.Context(surface)
            for layer in layers:
                node, width, height = self.page((layer,))
                surface.set_size(width, height)
                if node is not None:
                    node.draw(cr)
                cr.show_page()
            surface.finish()
            return
        node, width, height = self.page(layers)
        if fmt == "svg":
            surface = cairo.SVGSurface(path, width, height)
            surface.set_document_unit(cairo.SVGUnit.PX)
            if node is not None:
                node.draw(cairo.Context(surface))
            surface.finish()
            return
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(width * PNG_SCALE),
                                     int(height * PNG_SCALE))
        cr = cairo.Context(surface)
        cr.scale(PNG_SCALE, PNG_SCALE)
        if node is not None:
            node.draw(cr)
        surface.flush()
        surface.write_to_png(path)
        surface.finish()


def export_layout(layout: Layout, path: str, fmt: str | None = None) -> None:
    """Write ``layout`` to ``path`` as ``fmt`` (default: from the extension).
    Raises ``OSError`` or ``cairo.Error`` when it can't be written."""
    fmt = fmt or format_for_path(path)
    if fmt is None:
        raise ValueError(path)
    exporter = LayoutExporter(layout)
    try:
        exporter.export(path, fmt)
    finally:
        exporter.close()


__all__ = ["FORMATS", "MIME_TYPES", "LayoutExporter", "export_layout", "format_for_path"]
