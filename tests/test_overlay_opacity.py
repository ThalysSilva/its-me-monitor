import os
import unittest

from PySide6.QtWidgets import QApplication

from monitor_conexao.measurement import Reading
from monitor_conexao.windows import Overlay


class OverlayOpacityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_opacity_applies_to_all_rendered_content(self):
        overlay = Overlay(100)
        self.addCleanup(overlay.close)
        overlay.set_reading(Reading("stable", 34, 3, 60))
        overlay.show_overlay()
        overlay.details_button.click()
        self.app.processEvents()

        reference = overlay.grab().toImage()
        opaque_pixels = [(x, y) for y in range(reference.height()) for x in range(reference.width())
                         if reference.pixelColor(x, y).alpha() == 255]
        self.assertTrue(opaque_pixels)

        for opacity in (20, 60, 85):
            with self.subTest(opacity=opacity):
                overlay.set_opacity(opacity)
                self.app.processEvents()
                image = overlay.grab().toImage()
                self.assertEqual(image.size(), reference.size())
                largest_error = max(abs(image.pixelColor(x, y).alpha() - 255 * opacity / 100)
                                    for x, y in opaque_pixels)
                self.assertLessEqual(largest_error, 2)

        overlay.details_button.click()
        self.assertFalse(overlay.details.isVisible())
