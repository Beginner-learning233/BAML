"""Generate the BAML geometric mark at native icon resolutions."""
from pathlib import Path
import struct
from PySide6.QtCore import QBuffer, QIODevice, QPointF
from PySide6.QtGui import QColor, QImage, QPainter, QPolygonF, QLinearGradient

images = []
for size in (16, 24, 32, 48, 64, 128, 256):
    image = QImage(size, size, QImage.Format_ARGB32)
    image.fill(0)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 64, size / 64)
    gradient = QLinearGradient(0, 0, 46, 64)
    gradient.setColorAt(0, QColor("#009bff"))
    gradient.setColorAt(1, QColor("#1147ad"))
    p.setBrush(gradient)
    from PySide6.QtCore import Qt
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(1, 1, 62, 62, 14, 14)
    for color, points in [
        ("#ffffff", [(11, 49), (26, 14), (43, 14), (49, 21), (45, 29), (38, 32),
                     (43, 36), (39, 45), (32, 49)]),
        ("#0c65cc", [(29, 22), (39, 22), (36, 28), (26, 28)]),
        ("#0e59bd", [(24, 35), (34, 35), (31, 41), (21, 41)]),
        ("#68f5ff", [(41, 50), (51, 30), (55, 50)])]:
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(*pt) for pt in points]))
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    assert image.save(buf, "PNG")
    images.append((size % 256, bytes(buf.data())))
header = struct.pack("<HHH", 0, 1, len(images))
payload = b""
for size, blob in images:
    header += struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(blob),
                          6 + len(images) * 16 + len(payload))
    payload += blob
(Path(__file__).resolve().parents[1] / "resources/baml.ico").write_bytes(header + payload)
