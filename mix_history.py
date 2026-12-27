"""Storico delle transizioni: si possono votare anche molto dopo."""

import time

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QPushButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget
)

import theme

from transitions import STYLES


ROLE = Qt.ItemDataRole.UserRole
ROW_HEIGHT = 36


class MixHistory:
    """Da unire alla finestra principale."""

    def build_history_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        note = QLabel(
            "Le ultime transizioni, la più recente in alto. Vota quando vuoi: "
            "il DJ usa di più quelle che ti piacciono. Per togliere un voto "
            "premilo ancora."
        )
        note.setObjectName("artistName")
        note.setWordWrap(True)
        layout.addWidget(note)

        tree = self.history_view = QTreeWidget()
        tree.setHeaderLabels(["QUANDO", "PASSAGGIO", "TECNICA", "VOTO"])
        tree.setRootIsDecorated(False)
        tree.setAlternatingRowColors(True)
        tree.setSelectionMode(QTreeWidget.SelectionMode.NoSelection)
        tree.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        tree.setMinimumHeight(120)
        header = tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)

        for column, width in ((0, 92), (2, 170), (3, 104)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            tree.setColumnWidth(column, width)

        layout.addWidget(tree, 1)

        for mix in self.memory.history:
            self._add_history_row(mix)
        return page

    def _add_history_row(self, mix):
        when = time.localtime(mix["when"])
        today = when[:3] == time.localtime()[:3]
        first, second = mix["titles"]
        style = STYLES.get(mix["style"], mix["style"]).split(" (")[0]
        text = f"{first} → {second}"
        item = QTreeWidgetItem([
            time.strftime("%H:%M" if today else "%d/%m  %H:%M", when),
            text, style
        ])
        item.setData(0, ROLE, mix)
        item.setSizeHint(3, QSize(0, ROW_HEIGHT))
        item.setToolTip(1, text)
        item.setToolTip(2, style)
        self.history_view.insertTopLevelItem(0, item)

        cell = QWidget()
        cell.setObjectName("voteCell")
        cell.setStyleSheet(
            "#voteCell { background: transparent; }"
            "QPushButton { padding: 0; font-size: 13px; }"
            f"QPushButton:checked {{ background: {theme.PURPLE}; }}"
        )
        row = QHBoxLayout(cell)
        row.setContentsMargins(2, 0, 2, 0)
        row.setSpacing(5)
        buttons = {}

        for value, face in ((1, "👍"), (-1, "👎")):
            button = buttons[value] = QPushButton(face)
            button.setObjectName("small")
            button.setCheckable(True)
            button.setFixedHeight(24)
            button.setToolTip("Mi piace" if value > 0 else "Non mi piace")
            button.clicked.connect(
                lambda checked, v=value: self.say(
                    self.cmd_vote(v if checked else 0, plan=mix)
                )
            )
            row.addWidget(button)

        cell.buttons = buttons
        self.history_view.setItemWidget(item, 3, cell)
        self._show_history_vote(item)

    def _show_history_vote(self, item):
        value = self.memory.vote_of(item.data(0, ROLE))

        for key, button in (
            self.history_view.itemWidget(item, 3).buttons.items()
        ):
            button.setChecked(key == value)

    def show_history_votes(self):
        """Stessi brani e stessa tecnica hanno un voto solo."""
        for index in range(self.history_view.topLevelItemCount()):
            self._show_history_vote(self.history_view.topLevelItem(index))

    def remember_mix(self, plan):
        titles = [
            (self.library.get_track(plan[key]) or {}).get("title", "?")
            for key in ("from_id", "track_id")
        ]
        self._add_history_row(self.memory.add_mix(plan, titles))
        view = self.history_view

        while view.topLevelItemCount() > len(self.memory.history):
            view.takeTopLevelItem(view.topLevelItemCount() - 1)
