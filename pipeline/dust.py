"""ufo2ft filter: drop dust contours. Runs after fontmake's overlap removal, which leaves
specks of ~0 area (a few per font). They are invisible, but otfautohint asserts on a
one-segment contour, and they are junk in any case.

  fontmake ... --filter "..." --filter "pipeline.dust::DustFilter"
"""
from fontTools.pens.areaPen import AreaPen
from fontTools.pens.recordingPen import RecordingPen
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
        # Round to the grid here and drop segments that end where they start: left in, they
        # compile to zero-length curves (checkers call them overlapping path segments).
        rec = RecordingPen()
        glyph.draw(rec)
        ops, cur = [], None
        for op, pts in rec.value:
            pts = tuple((round(x), round(y)) for x, y in pts)
            if op in ("lineTo", "curveTo", "qCurveTo") and pts[-1] == cur and all(
                    abs(x - cur[0]) <= 3 and abs(y - cur[1]) <= 3 for x, y in pts):
                continue  # ends where it starts and never leaves: a zero-length segment or a speck of a loop
            ops.append((op, pts))
            cur = pts[-1] if pts else cur
        if ops == rec.value and not dust:
            return False
        glyph.clearContours()
        _replay(ops, glyph.getPen())
        return True


def _replay(ops, pen):
    for op, pts in ops:
        getattr(pen, op)(*pts)
