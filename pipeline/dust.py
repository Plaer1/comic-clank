"""ufo2ft filter: drop dust contours. Runs after fontmake's overlap removal, which leaves
specks of ~0 area (a few per font). They are invisible, but otfautohint asserts on a
one-segment contour, and they are junk in any case.

  fontmake ... --filter "..." --filter "pipeline.dust::DustFilter"
"""
from fontTools.pens.areaPen import AreaPen
from ufo2ft.filters import BaseFilter

AREA = 30  # units^2. The smallest real shapes (Light dots, kept hairline pockets) are > 300.


class DustFilter(BaseFilter):
    def filter(self, glyph):
        dust = []
        for contour in glyph:
            pen = AreaPen()
            contour.draw(pen)
            if abs(pen.value) < AREA:
                dust.append(contour)
        for contour in dust:
            glyph.contours.remove(contour)
        return bool(dust)
