"""Installed printer drivers must use the content of the page (nothing is printed).

CUPS 2.4.21 returned no data to the Canon UFR II driver, so a blank page came out with black bars.
Run after every CUPS update: python3 -m unittest discover -s packages/luxos-printing/tests -p test_printer_drivers.py
Test a library that is not installed: LD_LIBRARY_PATH=DIR
"""
import os
import subprocess
import tempfile
import unittest

import cairo

A4 = (595, 842)
FILTER = "/usr/lib/cups/filter/rastertoufr2"
PPD = "/usr/share/cups/model/CNRCUPSMF4100ZK.ppd"


def make_pdf(path, gray):
    surface = cairo.PDFSurface(path, *A4)
    page = cairo.Context(surface)
    page.set_source_rgb(gray, gray, gray)
    page.paint()
    page.show_page()
    surface.finish()


@unittest.skipUnless(os.path.exists(FILTER) and os.path.exists(PPD), "Canon UFR II driver is not installed")
class CanonUfr2(unittest.TestCase):
    def printer_data(self, gray):
        with tempfile.TemporaryDirectory() as folder:
            pdf = os.path.join(folder, "page.pdf")
            raster = os.path.join(folder, "page.ras")
            make_pdf(pdf, gray)
            with open(raster, "wb") as output:
                subprocess.run(["cupsfilter", "-p", PPD, "-m", "application/vnd.cups-raster", pdf],
                               stdout=output, stderr=subprocess.DEVNULL, check=True)
            return subprocess.run([FILTER, "1", "test", "page", "1", "PageSize=A4", raster],
                                  env={**os.environ, "PPD": PPD}, capture_output=True, check=True, timeout=60).stdout

    def test_page_content_reaches_the_printer(self):
        blank = self.printer_data(gray=1)
        black = self.printer_data(gray=0)
        self.assertFalse(blank == black, "the driver ignores the page")

    def test_blank_page_is_small(self):
        self.assertLess(len(self.printer_data(gray=1)), 10_000)


if __name__ == "__main__":
    unittest.main()
