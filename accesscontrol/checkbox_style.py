"""Shared checkbox indicators for the application and SQL monitor."""
from .config import resource_path


def apply_checkbox_style(app):
    tick = resource_path('assets/check.png').as_posix()
    app.setStyleSheet(app.styleSheet() + """
        QCheckBox::indicator, QMenu::indicator:non-exclusive {
            width: 18px; height: 18px; border-radius: 3px;
            background-color: #182638; border: 2px solid #d4e2f0;
        }
        QCheckBox::indicator:checked, QMenu::indicator:non-exclusive:checked {
            background-color: #1565a6; border-color: #cdeaff; image: url("%s");
        }
        QCheckBox::indicator:disabled { border-color: #98a8b8; background-color: #394959; }
        QCheckBox::indicator:checked:disabled { background-color: #45647b; }
    """ % tick)
