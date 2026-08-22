from __future__ import annotations

import json
import sys
from pathlib import Path

from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.review.manager import ReviewManager
from frontend_analyzer.storage.database import AnalyzerDatabase


def run_desktop(config_path: str) -> int:
    try:
        from PySide6.QtCore import QProcess, QTimer
        from PySide6.QtWidgets import (
            QApplication,
            QHBoxLayout,
            QLabel,
            QListWidget,
            QMainWindow,
            QMessageBox,
            QPushButton,
            QSplitter,
            QSystemTrayIcon,
            QTextEdit,
            QVBoxLayout,
            QWidget,
        )
        from PySide6.QtGui import QAction, QIcon
    except ImportError as exc:
        raise RuntimeError('Install desktop extras: pip install -e ".[desktop]"') from exc

    config = AnalyzerConfig.load(config_path)

    class Window(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Frontend API Adaptation Assistant")
            self.resize(1180, 760)
            self.monitor = QProcess(self)
            self.monitor.setProcessChannelMode(QProcess.MergedChannels)
            self.monitor.readyReadStandardOutput.connect(self._read_monitor)
            self.monitor.finished.connect(lambda *_: self.status.setText("Monitoring stopped"))

            root = QWidget(); self.setCentralWidget(root)
            outer = QVBoxLayout(root)
            header = QHBoxLayout()
            self.status = QLabel("Stopped")
            self.start_button = QPushButton("Start Monitoring")
            self.stop_button = QPushButton("Stop")
            self.start_button.clicked.connect(self.start_monitor)
            self.stop_button.clicked.connect(self.stop_monitor)
            header.addWidget(QLabel(f"Project: {config.project_name}"))
            header.addStretch(1); header.addWidget(self.status); header.addWidget(self.start_button); header.addWidget(self.stop_button)
            outer.addLayout(header)

            splitter = QSplitter()
            self.runs = QListWidget()
            self.runs.currentTextChanged.connect(self.show_run)
            self.details = QTextEdit(); self.details.setReadOnly(True)
            splitter.addWidget(self.runs); splitter.addWidget(self.details); splitter.setStretchFactor(1, 1)
            outer.addWidget(splitter, 1)

            buttons = QHBoxLayout()
            self.accept_button = QPushButton("Accept")
            self.decline_button = QPushButton("Decline")
            self.refresh_button = QPushButton("Refresh Runs")
            self.accept_button.clicked.connect(self.accept_current)
            self.decline_button.clicked.connect(self.decline_current)
            self.refresh_button.clicked.connect(self.refresh_runs)
            buttons.addWidget(self.refresh_button); buttons.addStretch(1); buttons.addWidget(self.decline_button); buttons.addWidget(self.accept_button)
            outer.addLayout(buttons)

            self.log = QTextEdit(); self.log.setReadOnly(True); self.log.setMaximumHeight(180)
            outer.addWidget(QLabel("Background activity")); outer.addWidget(self.log)

            self.timer = QTimer(self); self.timer.timeout.connect(self.refresh_runs); self.timer.start(2000)
            self.refresh_runs()

            self.tray = QSystemTrayIcon(self)
            self.tray.setToolTip("Frontend API Adaptation Assistant")
            menu = self.tray.contextMenu() or None
            from PySide6.QtWidgets import QMenu
            menu = QMenu()
            show_action = QAction("Show", self); show_action.triggered.connect(self.showNormal)
            start_action = QAction("Start monitoring", self); start_action.triggered.connect(self.start_monitor)
            quit_action = QAction("Quit", self); quit_action.triggered.connect(QApplication.instance().quit)
            menu.addAction(show_action); menu.addAction(start_action); menu.addSeparator(); menu.addAction(quit_action)
            self.tray.setContextMenu(menu); self.tray.show()

        def start_monitor(self):
            if self.monitor.state() != QProcess.NotRunning:
                return
            self.monitor.setProgram(sys.executable)
            self.monitor.setArguments(["-m", "frontend_analyzer.cli", "monitor", "--config", config_path])
            self.monitor.start()
            self.status.setText("Monitoring active")

        def stop_monitor(self):
            if self.monitor.state() != QProcess.NotRunning:
                self.monitor.terminate()

        def _read_monitor(self):
            data = bytes(self.monitor.readAllStandardOutput()).decode("utf-8", errors="replace")
            self.log.moveCursor(self.log.textCursor().End)
            self.log.insertPlainText(data)
            if "ready for developer review" in data.lower():
                self.tray.showMessage("Frontend adaptation ready", "A schema-change patch is ready for review.")
                self.refresh_runs()

        def refresh_runs(self):
            selected = self.runs.currentItem().text() if self.runs.currentItem() else None
            db = AnalyzerDatabase(config.db_path)
            try:
                rows = db.list_runs(100)
            finally:
                db.close()
            labels = [f"{r['run_id']} | {r['status']} | {r.get('recommendation') or '-'}" for r in rows]
            if [self.runs.item(i).text() for i in range(self.runs.count())] != labels:
                self.runs.clear(); self.runs.addItems(labels)
                if selected and selected in labels:
                    self.runs.setCurrentRow(labels.index(selected))

        def current_run_id(self):
            item = self.runs.currentItem()
            return item.text().split(" | ", 1)[0] if item else None

        def show_run(self, _label):
            run_id = self.current_run_id()
            if not run_id:
                return
            review_path = config.run_path / run_id / "review_bundle.json"
            patch_path = config.run_path / run_id / "patch.diff"
            if review_path.exists():
                bundle = json.loads(review_path.read_text(encoding="utf-8"))
                text = json.dumps(bundle, indent=2, ensure_ascii=False)
                if patch_path.exists():
                    text += "\n\n--- PATCH ---\n" + patch_path.read_text(encoding="utf-8")
            else:
                text = "Run is still processing."
            self.details.setPlainText(text)

        def accept_current(self):
            run_id = self.current_run_id()
            if not run_id: return
            try:
                files = ReviewManager(config).accept(run_id)
            except Exception as exc:
                QMessageBox.critical(self, "Cannot accept", str(exc)); return
            QMessageBox.information(self, "Accepted", "Updated:\n" + "\n".join(files)); self.refresh_runs()

        def decline_current(self):
            run_id = self.current_run_id()
            if not run_id: return
            try:
                ReviewManager(config).decline(run_id)
            except Exception as exc:
                QMessageBox.critical(self, "Cannot decline", str(exc)); return
            QMessageBox.information(self, "Declined", "Candidate was declined; developer source was not changed."); self.refresh_runs()

        def closeEvent(self, event):
            # Desktop assistant continues in the system tray by default.
            event.ignore(); self.hide(); self.tray.showMessage("Assistant still running", "The development-time assistant is available in the system tray.")

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    window = Window(); window.show()
    return app.exec()
