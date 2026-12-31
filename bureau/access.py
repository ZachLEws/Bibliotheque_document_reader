"""Keyboard and screen reader support shared by the windows. It changes no file and no setting."""
# Path from repository root: bureau/access.py
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QApplication,
                               QComboBox, QLabel, QLineEdit, QPlainTextEdit, QScrollArea, QSplitter, QTextEdit,
                               QWidget)

INPUTS = (QLineEdit, QComboBox, QAbstractSpinBox, QAbstractSlider, QAbstractItemView, QPlainTextEdit, QTextEdit)


def announce(widget, text):
    """Have a screen reader say a change it would not notice, without moving the focus."""
    if text:
        QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(widget, text))


def em(widget, characters):
    """A width that grows with the text size."""
    return widget.fontMetrics().averageCharWidth() * characters


def _spoken(text):
    """Without the mnemonic marker and the trailing colon."""
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&").strip().rstrip(" :")


def name_widget(widget, labelled):
    """Give a control that has no name one from what it already shows."""
    if widget.accessibleName():
        return
    if isinstance(widget, QAbstractButton):
        # a symbol alone ("◀", "+") says nothing: the tooltip does
        if widget.toolTip() and not any(c.isalpha() for c in widget.text()):
            widget.setAccessibleName(widget.toolTip().split("\n")[0])
        return
    if not isinstance(widget, INPUTS) or widget in labelled:
        return
    text = widget.placeholderText() if isinstance(widget, (QLineEdit, QPlainTextEdit, QTextEdit)) else ""
    text = text or widget.toolTip().split("\n")[0]
    if not text and widget.window() is not widget:
        text = widget.window().windowTitle()
    if text:
        widget.setAccessibleName(_spoken(text))


def prepare(window):
    """Names for the controls of a window, and Tab that leaves the plain text fields."""
    labelled = {label.buddy() for label in window.findChildren(QLabel) if label.buddy()}
    for widget in window.findChildren(QWidget):
        name_widget(widget, labelled)
        # a plain field, not the code or document editors, where Tab writes a tab
        if type(widget) is QPlainTextEdit:
            widget.setTabChangesFocus(True)


class Prepare(QObject):
    """Prepares every window as it is shown."""
    def eventFilter(self, widget, event):
        if event.type() == QEvent.Show and isinstance(widget, QWidget) and widget.isWindow():
            prepare(widget)
        return False


def _in_layout(layout):
    for n in range(layout.count()):
        item = layout.itemAt(n)
        if item.widget():
            yield from _in_order(item.widget())
        elif item.layout():
            yield from _in_layout(item.layout())


def _in_order(widget):
    """The widget and what it holds, in the order they are laid out on screen."""
    if widget.focusPolicy() & Qt.TabFocus and not widget.focusProxy():
        yield widget
    if isinstance(widget, QSplitter):
        for n in range(widget.count()):
            yield from _in_order(widget.widget(n))
    elif isinstance(widget, QScrollArea):
        if widget.widget():
            yield from _in_order(widget.widget())
    elif isinstance(widget, (QAbstractSpinBox, QComboBox, QAbstractItemView)):
        return  # their inner parts are not stops of their own
    elif widget.layout():
        yield from _in_layout(widget.layout())


def tab_order(window):
    """Tab follows the layout, rather than the order the widgets happened to be created in."""
    found = list(_in_layout(window.layout()))
    for first, second in zip(found, found[1:]):
        QWidget.setTabOrder(first, second)


def unless_button(run):
    """For a shortcut on Space or Enter: a focused button keeps its key."""
    def pressed():
        focused = QApplication.focusWidget()
        if isinstance(focused, QAbstractButton):
            focused.click()
        else:
            run()
    return pressed


def leave_editor(editor, event):
    """Ctrl+Tab and Ctrl+Shift+Tab leave a text editor, where Tab alone writes. True if it was one."""
    if event.key() not in (Qt.Key_Tab, Qt.Key_Backtab) or not event.modifiers() & Qt.ControlModifier:
        return False
    forward = not (event.key() == Qt.Key_Backtab or event.modifiers() & Qt.ShiftModifier)
    editor.setTabChangesFocus(True)  # Qt's text fields refuse to give up the focus otherwise
    editor.focusNextPrevChild(forward)
    editor.setTabChangesFocus(False)
    return True
