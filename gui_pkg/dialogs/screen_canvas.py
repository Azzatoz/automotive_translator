"""Предпросмотр в координатах исходного PNG. Масштаб окна не влияет на замеры."""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QGraphicsScene, QGraphicsView

from gui_pkg.logic.screen_preview import Label, Screen, ScreenProject
from gui_pkg.logic.screen_stitch import Page


@dataclass
class Preview:
    text: str
    drawn: str
    font: QFont
    flags: int
    width: int
    height: int
    overflow: bool
    clipped: bool


def _observed_size(label: Label, family: str, size: int) -> int:
    """Без размера в макете: подпись уже стоит на экране, значит, она там помещалась."""
    font = QFont(family)
    font.setPixelSize(size)
    line = max((QFontMetricsF(font).horizontalAdvance(t) for t in label.text.split("\n")), default=0)
    room = label.bounds[2] - label.bounds[0]
    return max(8, int(size * room / line)) if line > room else size


def measure(project: ScreenProject, label: Label, family: str) -> Preview:
    layout = label.layout(project.rows.get(label.row_id))
    text = project.translation(label)
    font = QFont(family)
    size = label.size(layout)
    if not layout.size and not label.custom_size:
        size = _observed_size(label, family, size)
    font.setPixelSize(size)
    metrics = QFontMetricsF(font)
    # Со шрифтом ГУ ширина на снимке и в Qt расходится до 1% из-за округления.
    width = label.width
    if text == label.text:  # уже стоит на экране, отступы макета могли ужаться
        width = max(width, label.bounds[2] - label.bounds[0])
    room = width * 1.015 + 1
    flags = Qt.AlignmentFlag.AlignCenter.value
    if layout.expand_to:
        flags = Qt.AlignmentFlag.AlignLeft.value | Qt.AlignmentFlag.AlignVCenter.value
    if label.lines(layout) > 1:
        flags |= Qt.TextFlag.TextWordWrap.value
    rect = metrics.boundingRect(QRectF(0, 0, room, label.height), flags, text)
    # Qt включает верхние и нижние поля шрифта в высоту каждой строки. На ГУ
    # две строки Roboto 32 px помещаются в 81 px, хотя Qt выделяет под них 86.
    # Считаем переносы отдельно, а по высоте проверяем сами глифы и шаг строк.
    spacing = max(1.0, metrics.lineSpacing())
    wraps = max(0, round((rect.height() - metrics.height()) / spacing))
    height = metrics.tightBoundingRect(text.replace("\n", " ")).height() + wraps * spacing
    # UI Automator отдаёт видимую часть элемента. Ниже размера шрифта — срез края списка.
    clipped = label.height < (layout.size or (16 if label.scroll_edge else 0))
    overflow = rect.width() > room or height > label.height or wraps + 1 > label.lines(layout)
    if overflow and label.scroll_edge and not label.full_height:
        # Полной высоты нет ни на одном снимке. Судить можно только по числу строк из макета.
        limit = label.custom_lines or layout.lines
        clipped = clipped or not (limit and (rect.width() > room or wraps + 1 > limit))
    drawn = text
    if rect.width() > room and label.lines(layout) == 1:
        mode = {"start": Qt.TextElideMode.ElideLeft, "middle": Qt.TextElideMode.ElideMiddle,
                "end": Qt.TextElideMode.ElideRight}.get(layout.ellipsize)
        if mode:
            drawn = metrics.elidedText(text, mode, label.width)
        else:
            flags = Qt.AlignmentFlag.AlignLeft.value | Qt.AlignmentFlag.AlignVCenter.value
    return Preview(text, drawn, font, flags, ceil(rect.width()), ceil(height),
                   bool(text and overflow and not clipped), clipped)


def _rect(label: Label) -> QRectF:
    _, y, _, b = label.area or label.bounds
    return QRectF(label.left, y, label.width, b - y)


def _look(image: QImage, label: Label) -> tuple[QColor, QColor, Qt.AlignmentFlag]:
    """Фон, цвет текста и выравнивание подписи по самому снимку."""
    x, y, r, b = label.bounds
    # Медиана яркости углов менее чувствительна к одному значку на фоне.
    corners = [image.pixelColor(i, j) for i in (x, r - 1) for j in (y, b - 1)]
    bg = sorted(corners, key=QColor.lightness)[1]
    step = max(1, (r - x) * (b - y) // 20000)
    fg, contrast = bg, 0
    left, right = r, x
    for j in range(y, b, 2):
        for i in range(x, r, step):
            color = image.pixelColor(i, j)
            diff = (abs(color.red() - bg.red()) + abs(color.green() - bg.green()) + abs(color.blue() - bg.blue()))
            if diff > contrast:
                fg, contrast = color, diff
            if diff > 120:
                left, right = min(left, i), max(right, i)
    if contrast < 120:  # надписи нет или она почти сливается с фоном
        fg = QColor("#101828" if bg.lightness() > 140 else "#ffffff")
    before, after = left - x, r - right
    side = Qt.AlignmentFlag.AlignHCenter
    if contrast >= 120 and abs(before - after) > 6:
        side = Qt.AlignmentFlag.AlignLeft if before < after else Qt.AlignmentFlag.AlignRight
    return bg, fg, side


class ScreenCanvas(QGraphicsView):
    picked = pyqtSignal(object)
    marked = pyqtSignal(list, int)  # область в координатах снимка и его номер
    framed = pyqtSignal(object, list)  # подпись и новое место под её текст
    menu_requested = pyqtSignal(object, object)  # подпись и точка на экране

    def __init__(self, previews: dict[str, Preview]):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setBackgroundBrush(QColor("#18212f"))
        self.setMouseTracking(True)
        self.rubberBandChanged.connect(self._band_changed)
        self._band = None
        self._looks = {}
        self._hover = None
        self.previews = previews
        self.labels = []
        self.selected = None
        self.framing: Label | None = None  # для неё сейчас обводят область
        self.original = False
        self._fit = True
        self._press = None
        # Склеенная страница: снимок служит неподвижной рамкой, список в ней прокручивается.
        self.page: Page | None = None
        self.scroll = 0
        self._shots: dict[int, tuple[Screen, QImage]] = {}
        self._owner: dict[str, int] = {}  # подпись списка → номер её снимка
        self._drag = None

    def load(self, screen: Screen, page: Page | None = None, screens: list[Screen] = ()) -> None:
        image = QImage(str(screen.png), "PNG")
        if image.isNull():
            raise ValueError(f"Не удалось прочитать {screen.png.name}")
        if any(l.bounds[2] > image.width() or l.bounds[3] > image.height() for l in screen.labels):
            raise ValueError(f"Координаты выходят за пределы {screen.png.name}. Проверьте поворот и разрешение.")
        self.image = image
        self.scene().clear()
        self.scene().addPixmap(QPixmap.fromImage(image))
        self.setSceneRect(QRectF(image.rect()))
        self.labels = screen.labels
        self.selected = self._hover = None
        self._looks = {}
        self._drag = None
        self._shots = {s.number: self._shots.get(s.number) or (s, QImage(str(s.png), "PNG"))
                       for s in screens} if page else {}
        same, self.page = page is not None and page == self.page, page
        self._frame = screen
        self.place_labels()
        self.scroll_to(page.tops[screen.number] if page else 0)
        if not same:
            self.fit()

    def place_labels(self):
        """Собрать подписи заново: снимок сменился или на нём появилась отметка."""
        if not self.page:
            self._owner = {}
            self.labels = self._frame.labels
            return
        screens = [screen for screen, _ in self._shots.values()]
        self._owner = {l.token: s.number for s in screens for l in s.labels if self.page.inside(l.bounds)}
        self.labels = ([l for l in self._frame.labels if l.token not in self._owner]
                       + self.page.visible_labels(screens))

    def scroll_to(self, top: float) -> None:
        limit = self.page.height - (self.page.view[3] - self.page.view[1]) if self.page else 0
        self.scroll = int(max(0, min(limit, top)))
        self._hover = None
        self.viewport().update()

    def _offset(self, label: Label) -> int:
        """Насколько подпись сдвинута на экране относительно своего снимка."""
        number = self._owner.get(label.token)
        return self.page.tops[number] - self.scroll if number is not None else 0

    def _placed(self, label: Label) -> QRectF:
        return _rect(label).translated(0, self._offset(label))

    def _view(self) -> QRectF:
        x1, y1, x2, y2 = self.page.view
        return QRectF(x1, y1, x2 - x1, y2 - y1)

    def reveal(self, label: Label) -> None:
        if label.token in self._owner:
            area, view = self._placed(label), self._view()
            if area.top() < view.top() or area.bottom() > view.bottom():
                self.scroll_to(self.scroll + area.center().y() - view.center().y())
        self.ensureVisible(self._placed(label))

    def fit(self):
        self._fit = True
        self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def actual_size(self):
        self._fit = False
        self.resetTransform()
        if self.selected:
            self.centerOn(self._placed(self.selected).center())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fit:
            self.fit()

    def wheelEvent(self, event):
        if not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if self.page and self._view().contains(self.mapToScene(event.position().toPoint())):
                self.scroll_to(self.scroll - event.angleDelta().y())
                event.accept()
            else:
                super().wheelEvent(event)
            return
        scale = 1.2 if event.angleDelta().y() > 0 else 1 / 1.2
        if 0.1 < self.transform().m11() * scale < 8:
            self._fit = False
            self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
            self.scale(scale, scale)

    @property
    def marking(self) -> bool:
        return self.dragMode() == QGraphicsView.DragMode.RubberBandDrag

    @marking.setter
    def marking(self, enabled):
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag if enabled else QGraphicsView.DragMode.ScrollHandDrag)
        self.viewport().setCursor(Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.OpenHandCursor)

    def _band_changed(self, _, start, end):
        if not start.isNull() or not end.isNull():
            self._band = QRectF(start, end).normalized().intersected(self.sceneRect()).toRect()

    def _label_at(self, point):
        pos = self.mapToScene(point)
        hits = [l for l in self.labels if self._placed(l).contains(pos)
                and (l.token not in self._owner or self._view().contains(pos))]
        return min(hits, key=lambda l: l.width * l.height, default=None)

    def mouseMoveEvent(self, event):
        if self._drag and event.buttons() & Qt.MouseButton.LeftButton:
            y, top = self._drag
            self.scroll_to(top + (y - event.pos().y()) / self.transform().m11())
            return
        super().mouseMoveEvent(event)
        if self.marking or event.buttons():
            return
        label = self._label_at(event.pos())
        if label is not self._hover:
            self._hover = label
            self.viewport().setCursor(
                Qt.CursorShape.PointingHandCursor if label else Qt.CursorShape.OpenHandCursor)
            preview = self.previews.get(label.token) if label else None
            self.viewport().setToolTip(f"{label.text or 'Область на картинке'}\n→ {preview.text or 'нет перевода'}"
                                       if preview else "")
            self.viewport().update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._hover = None
        self.viewport().update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.pos()
            if self.page and not self.marking and self._view().contains(self.mapToScene(event.pos())):
                self._drag = event.pos().y(), self.scroll
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        band, self._band = self._band, None
        self._drag = None
        if self.marking:
            if band and band.width() >= 8 and band.height() >= 8:
                if self.framing:
                    band.translate(0, -self._offset(self.framing))
                    band = band.intersected(self.image.rect())
                    self.framed.emit(self.framing, [band.left(), band.top(), band.left() + band.width(),
                                                    band.top() + band.height()])
                else:
                    self._mark(band)
        elif self._press is not None and (event.pos() - self._press).manhattanLength() < 5:
            label = self._label_at(event.pos())
            if label:
                self.picked.emit(label)
        self._press = None

    def contextMenuEvent(self, event):
        if label := self._label_at(event.pos()):
            self.menu_requested.emit(label, event.globalPos())

    def _mark(self, band):
        number = self._frame.number
        if self.page and self._view().contains(QRectF(band).center()):
            band = band.intersected(self._view().toRect())
            top = band.top() - self.page.view[1] + self.scroll
            window = self.page.view[3] - self.page.view[1]
            # Снимок, на котором отмеченное место видно целиком, иначе видно больше всего.
            number, start = max(self.page.tops.items(), key=lambda p: (
                min(top + band.height(), p[1] + window) - max(top, p[1]), p[0]))
            band = band.translated(0, self.scroll - start).intersected(self._view().toRect())
        self.marked.emit([band.left(), band.top(), band.left() + band.width(), band.top() + band.height()], number)

    def _draw_page(self, painter):
        view = self._view()
        painter.save()
        painter.setClipRect(view, Qt.ClipOperation.IntersectClip)
        for number, top in self.page.tops.items():  # свежий снимок ложится поверх старого
            image = self._shots[number][1]
            y = view.top() + top - self.scroll
            if y < view.bottom() and y + view.height() > view.top():
                painter.drawImage(QRectF(view.left(), y, view.width(), view.height()), image, view)
        size = view.height() * view.height() / self.page.height
        painter.fillRect(QRectF(view.right() - 10, view.top() + self.scroll * view.height() / self.page.height, 6, size),
                         QColor(148, 163, 184, 170))
        painter.restore()

    def drawForeground(self, painter, rect):
        if self.page:
            self._draw_page(painter)
        if self.original:
            return
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        labels = self.labels
        if self.selected and self.selected not in labels:
            labels = [*labels, self.selected]  # на странице её заменяет такая же с другого снимка
        for label in labels:
            shift = self._offset(label)
            area = _rect(label)
            if not rect.intersects(area.translated(0, shift)):
                continue
            painter.save()
            if label.token in self._owner:
                painter.setClipRect(self._view(), Qt.ClipOperation.IntersectClip)
            painter.translate(0, shift)
            preview = self.previews[label.token]
            if preview.text and preview.text != label.text and not preview.clipped:
                x, y, r, b = label.bounds
                if label.token not in self._looks:
                    self._looks[label.token] = _look(
                        self._shots[self._owner[label.token]][1] if label.token in self._owner else self.image, label)
                bg, fg, side = self._looks[label.token]
                flags = preview.flags
                if flags & Qt.AlignmentFlag.AlignHCenter.value:
                    flags = flags & ~Qt.AlignmentFlag.AlignHCenter.value | side.value
                painter.save()
                painter.setClipRect(area.united(QRectF(x, y, r - x, b - y)), Qt.ClipOperation.IntersectClip)
                # Область бывает шире старой надписи: закрываем её саму и место под новый текст.
                painter.fillRect(QRectF(x, y, r - x, b - y), bg)
                spare = max(0.0, (area.width() - preview.width) / 2)
                painter.fillRect(area.adjusted(spare, 0, -spare, 0), bg)
                painter.setFont(preview.font)
                painter.setPen(fg)
                # Срезанную подпись рисуем целиком: внизу экрана скрыт её низ, вверху верх.
                top = area.top() if label.area else y if y + b > self.image.height() else b - label.height
                painter.drawText(QRectF(area.x(), top, area.width(), label.height), flags, preview.drawn)
                painter.restore()
            # Ярко выделяем только то, что требует внимания.
            color = QColor("#ef4444" if preview.overflow else ("#38bdf8" if label.row_id else "#fbbf24"))
            if label.row_id and not preview.overflow and label is not self._hover:
                color.setAlpha(70)
            pen = QPen(color, 2 if preview.overflow or label is self._hover else 1)
            if preview.clipped:
                pen.setStyle(Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawRect(area)
            painter.restore()
        if self.selected:
            if self.selected.token in self._owner:
                painter.setClipRect(self._view().adjusted(-20, -6, 20, 6), Qt.ClipOperation.IntersectClip)
            pen = QPen(QColor("#22d3ee"), 3)
            pen.setCosmetic(True)
            painter.setPen(pen)
            margin = 4 / self.transform().m11()
            painter.drawRect(self._placed(self.selected).adjusted(-margin, -margin, margin, margin))
