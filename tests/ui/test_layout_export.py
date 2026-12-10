"""Layout export to PDF, PNG and SVG."""

from __future__ import annotations

import os
import re
import tempfile
import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from vibemapp.mock_service import voyager_layout  # noqa: E402
from vibemapp.ui import layout_export  # noqa: E402


class FormatTests(unittest.TestCase):
    def test_format_for_path(self) -> None:
        self.assertEqual(layout_export.format_for_path("/a/b.PDF"), "pdf")
        self.assertEqual(layout_export.format_for_path("x.svg"), "svg")
        self.assertIsNone(layout_export.format_for_path("x.jpg"))
        self.assertIsNone(layout_export.format_for_path("noext"))


@unittest.skipUnless(Gtk.init_check(), "needs a display")
class ExportTests(unittest.TestCase):
    def setUp(self) -> None:
        Adw.init()
        self.layout = voyager_layout()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, name: str) -> str:
        return os.path.join(self.tmp.name, name)

    def test_png_holds_every_layer(self) -> None:
        import cairo
        layout_export.export_layout(self.layout, self.path("a.png"))
        image = cairo.ImageSurface.create_from_png(self.path("a.png"))
        exporter = layout_export.LayoutExporter(self.layout)
        self.addCleanup(exporter.close)
        _node, width, height = exporter.page(self.layout.layers)
        self.assertEqual(image.get_width(), int(width * layout_export.PNG_SCALE))
        self.assertEqual(image.get_height(), int(height * layout_export.PNG_SCALE))
        self.assertGreater(height, len(self.layout.layers) * exporter.board_h)

    def test_pdf_has_a_page_per_layer(self) -> None:
        layout_export.export_layout(self.layout, self.path("a.pdf"))
        with open(self.path("a.pdf"), "rb") as f:
            data = f.read()
        self.assertTrue(data.startswith(b"%PDF"))
        pages = re.findall(rb"/Type\s*/Page\b(?!s)", data)
        self.assertEqual(len(pages), len(self.layout.layers))

    def test_svg_is_vector(self) -> None:
        layout_export.export_layout(self.layout, self.path("a.svg"))
        with open(self.path("a.svg"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("<svg", text)
        self.assertNotIn("<image", text)

    def test_unknown_format(self) -> None:
        with self.assertRaises(ValueError):
            layout_export.export_layout(self.layout, self.path("a.jpg"))
