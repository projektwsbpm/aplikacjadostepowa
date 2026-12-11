"""Painted wall-controller elements; camera lenses are decorative, not a live feed."""
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W


class StatusRing(W.QPushButton):
    def __init__(self,parent=None):
        super().__init__('Naciśnij, aby rozpocząć\nlub użyj spacji',parent)
        self.color=G.QColor('#94a3b8')
        self.setFixedSize(300,300)
        self.setCursor(C.Qt.PointingHandCursor)
        self.setAccessibleName('Rozpocznij odczyt twarzy')
        self.compact=False

    def set_compact(self, compact):
        self.compact=bool(compact)
        self.update()

    def set_status(self,text,color):
        self.setText(text)
        self.color=G.QColor(color)
        self.setAccessibleName(text)
        self.update()

    def paintEvent(self,event):
        p=G.QPainter(self)
        p.setRenderHint(G.QPainter.Antialiasing)
        center=C.QPointF(150,150)
        glow=G.QRadialGradient(center,148)
        transparent=G.QColor(self.color);transparent.setAlpha(0)
        light=G.QColor(self.color);light.setAlpha(65)
        glow.setColorAt(0.82,transparent);glow.setColorAt(0.89,light);glow.setColorAt(1,transparent)
        p.setPen(C.Qt.NoPen);p.setBrush(glow);p.drawEllipse(center,148,148)
        p.setBrush(G.QColor('#080b10'));p.setPen(G.QPen(G.QColor('#363a41'),2));p.drawEllipse(center,132,132)
        p.setBrush(C.Qt.NoBrush);p.setPen(G.QPen(self.color,5));p.drawEllipse(center,124,124)
        face=G.QRadialGradient(C.QPointF(125,110),160)
        face.setColorAt(0,G.QColor('#202832'));face.setColorAt(1,G.QColor('#090c10'))
        p.setBrush(face);p.setPen(C.Qt.NoPen);p.drawEllipse(center,118,118)
        p.setPen(self.color);font=p.font();font.setPixelSize(15 if self.compact else 23);font.setBold(True);p.setFont(font)
        p.drawText(C.QRectF(58,70,184,160),C.Qt.AlignCenter|C.Qt.TextWordWrap,self.text())
        if self.hasFocus() and self.isEnabled():
            p.setBrush(C.Qt.NoBrush);p.setPen(G.QPen(self.color,1,C.Qt.DotLine));p.drawEllipse(center,138,138)


class CameraSymbols(W.QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setFixedSize(100,110)
        self.setAccessibleName('Symbole dwóch kamer')
        self.setToolTip('Dwie kamery — ilustracja kontrolera, bez podglądu obrazu')

    def paintEvent(self,event):
        p=G.QPainter(self);p.setRenderHint(G.QPainter.Antialiasing)
        p.setBrush(G.QColor('#101318'));p.setPen(G.QPen(G.QColor('#363b43'),2))
        p.drawRoundedRect(C.QRectF(22,4,56,102),28,28)
        for y in (31,79):
            p.setBrush(G.QColor('#05070a'));p.setPen(G.QPen(G.QColor('#373c45'),2));p.drawEllipse(C.QPointF(50,y),21,21)
            lens=G.QRadialGradient(C.QPointF(46,y-4),15)
            lens.setColorAt(0,G.QColor('#344566'));lens.setColorAt(0.5,G.QColor('#121e31'));lens.setColorAt(1,G.QColor('#080c12'))
            p.setBrush(lens);p.setPen(C.Qt.NoPen);p.drawEllipse(C.QPointF(50,y),14,14)
            p.setBrush(G.QColor('#657a9c'));p.drawEllipse(C.QPointF(46,y-5),3,3)
