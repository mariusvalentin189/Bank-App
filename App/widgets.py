"""Small reusable widgets and helpers for the My Bank interface."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout, QWidget


def repolish(widget: QWidget) -> None:
    """Re-apply the stylesheet after a dynamic property changed."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def make_label(text="", object_name="", *, wrap=False, align=None) -> QLabel:
    label = QLabel(text)
    if object_name:
        label.setObjectName(object_name)
    if wrap:
        label.setWordWrap(True)
    if align is not None:
        label.setAlignment(align)
    return label


def make_button(text, object_name="SecondaryButton", on_click=None) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName(object_name)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if on_click is not None:
        # Drop the "checked" flag that Qt sends, so handlers receive no arguments.
        button.clicked.connect(lambda checked=False: on_click())
    return button


def primary_button(text, on_click=None) -> QPushButton:
    return make_button(text, "PrimaryButton", on_click)


def secondary_button(text, on_click=None) -> QPushButton:
    return make_button(text, "SecondaryButton", on_click)


def small_button(text, on_click=None) -> QPushButton:
    return make_button(text, "SmallButton", on_click)


def danger_button(text, on_click=None) -> QPushButton:
    return make_button(text, "DangerButton", on_click)


def link_button(text, on_click=None) -> QPushButton:
    return make_button(text, "LinkButton", on_click)


def make_brand_mark(size: int = 34) -> QLabel:
    mark = QLabel("M")
    mark.setObjectName("BrandMark")
    mark.setFixedSize(size, size)
    mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return mark


def make_badge(text: str, tone: str = "blue") -> QLabel:
    badge = QLabel(text)
    badge.setObjectName("Badge")
    badge.setProperty("tone", tone)
    badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return badge


def set_badge(badge: QLabel, text: str, tone: str) -> None:
    badge.setText(text)
    badge.setProperty("tone", tone)
    repolish(badge)


def make_header(title: str, subtitle: str = "") -> QWidget:
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(3)
    layout.addWidget(make_label(title, "PageTitle"))
    if subtitle:
        layout.addWidget(make_label(subtitle, "PageSubtitle", wrap=True))
    return box


def separator() -> QFrame:
    line = QFrame()
    line.setObjectName("Divider")
    line.setFixedHeight(1)
    return line


def shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "..."


def clear_layout(layout) -> None:
    """Remove and delete all widgets and child layouts from a layout."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        else:
            child = item.layout()
            if child is not None:
                clear_layout(child)


class Card(QFrame):
    def __init__(self, margins=(20, 18, 20, 18), spacing: int = 12):
        super().__init__()
        self.setObjectName("Card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(*margins)
        self.body.setSpacing(spacing)


class Banner(QLabel):
    """A colored message line. Hidden until there is a message."""

    def __init__(self):
        super().__init__()
        self.setObjectName("Banner")
        self.setWordWrap(True)
        self.setVisible(False)

    def show_message(self, text: str, state: str = "info") -> None:
        self.setText(text)
        self.setProperty("state", state)
        repolish(self)
        self.setVisible(True)

    def clear(self) -> None:
        self.setText("")
        self.setVisible(False)


class Field(QWidget):
    """A label above an input widget, with an optional hint under it."""

    def __init__(self, label_text: str, widget: QWidget, hint_text: str = ""):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        self.label_widget = make_label(label_text, "FieldLabel")
        layout.addWidget(self.label_widget)
        layout.addWidget(widget)
        if hint_text:
            layout.addWidget(make_label(hint_text, "HintLabel", wrap=True))
