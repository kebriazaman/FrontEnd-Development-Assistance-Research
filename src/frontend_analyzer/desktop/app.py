from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.review.manager import ReviewManager
from frontend_analyzer.storage.database import AnalyzerDatabase


def _friendly_status(row: dict[str, Any], review_ready: bool) -> str:
    decision = (row.get("decision") or "").lower()
    if decision == "accepted":
        return "Accepted"
    if decision == "declined":
        return "Declined"
    status = (row.get("status") or "").lower()
    if status in {"failed", "error"}:
        return "Failed"
    if review_ready and not decision:
        return "Needs your decision"
    if status in {"review_ready", "ready"}:
        return "Needs your decision"
    return "Still working…"


def _needs_decision(row: dict[str, Any], review_ready: bool) -> bool:
    decision = (row.get("decision") or "").strip()
    if decision:
        return False
    status = (row.get("status") or "").lower()
    if status in {"accepted", "declined", "failed", "error"}:
        return False
    return review_ready or status in {"review_ready", "ready"}


def _format_schema_changes(changes: list[dict[str, Any]] | None) -> str:
    if not changes:
        return "Schema change details are not available yet."
    lines: list[str] = []
    for change in changes:
        kind = change.get("kind") or "change"
        old_path = change.get("old_path")
        new_path = change.get("new_path")
        path = change.get("path")
        if kind == "field_renamed" and old_path and new_path:
            lines.append(f"Field renamed: {old_path} → {new_path}")
        elif kind == "field_added" and (new_path or path):
            lines.append(f"Field added: {new_path or path}")
        elif kind == "field_removed" and (old_path or path):
            lines.append(f"Field removed: {old_path or path}")
        elif kind == "type_changed" and (path or old_path):
            lines.append(
                f"Type changed on {path or old_path}: "
                f"{change.get('old_type')} → {change.get('new_type')}"
            )
        else:
            lines.append(f"{kind}: {old_path or path or new_path or '(details in bundle)'}")
    return "\n".join(lines)


def _pass_fail(value: Any) -> str:
    if value is True:
        return "Pass"
    if value is False:
        return "Fail"
    if isinstance(value, str):
        upper = value.upper()
        if upper in {"PASS", "PASSED", "OK", "TRUE"}:
            return "Pass"
        if upper in {"FAIL", "FAILED", "FALSE"}:
            return "Fail"
        if upper in {"WARN", "WARNING"}:
            return "Warn"
        if upper in {"SKIP", "SKIPPED"}:
            return "Skip"
    return "—"


def _recommendation_label(raw: str | None) -> str:
    if not raw:
        return "—"
    key = raw.upper()
    if key == "ACCEPT":
        return "Accept"
    if key in {"REJECT", "DECLINE"}:
        return "Reject"
    if key in {"REVIEW", "MANUAL", "MANUAL_REVIEW"}:
        return "Manual review"
    return raw


def _plain_error(exc: BaseException) -> str:
    text = str(exc)
    lower = text.lower()
    if "refusing to overwrite" in lower or "developer source changed" in lower:
        return (
            "Your project files changed after this suggested fix was prepared.\n\n"
            "Accept was blocked so your newer edits are not overwritten.\n\n"
            f"Details: {text}\n\n"
            "If you still want to apply it after checking the files, use the CLI:\n"
            "fda accept --config <config> --run-id <run-id> --force"
        )
    if "recommends reject" in lower:
        return (
            "Automated checks recommend rejecting this fix.\n\n"
            f"{text}\n\n"
            "Review the checks and patch carefully. Force-accept is only available from the CLI."
        )
    if "not ready for review" in lower:
        return "This change is still being prepared. Wait until status is “Needs your decision.”"
    return text


def _build_summary_text(run_id: str, row: dict[str, Any] | None, bundle: dict[str, Any] | None, run_dir: Path) -> str:
    if bundle is None:
        status = (row or {}).get("status") or "processing"
        return (
            f"Run: {run_id}\n"
            f"Status: Still working… ({status})\n\n"
            "The assistant is still preparing a suggested fix "
            "(LLM adaptation, validation, and regression checks).\n"
            "Accept / Reject will unlock when the review is ready."
        )

    endpoint = bundle.get("endpoint") or {}
    method = endpoint.get("method") or "?"
    path = endpoint.get("path") or "?"
    recommendation = _recommendation_label(bundle.get("recommendation") or (row or {}).get("recommendation"))
    validation = bundle.get("validation") or {}
    regression = bundle.get("regression") or {}
    changed_files = bundle.get("changed_files") or []
    adaptation = bundle.get("adaptation") or {}
    summary = adaptation.get("summary") or "Suggested frontend adaptation is ready."

    lines = [
        f"Run: {run_id}",
        f"API: {method} {path}",
        f"Recommendation: {recommendation}",
        f"Validation: {_pass_fail(validation.get('passed'))}",
        f"Regression: {_pass_fail(regression.get('passed'))}",
        "",
        "What changed",
        _format_schema_changes(bundle.get("schema_change")),
        "",
        "Suggested fix",
        summary,
        "",
        "Files that would be updated",
    ]
    if changed_files:
        lines.extend(f"  • {item}" for item in changed_files)
    else:
        lines.append("  (none listed)")

    diff_dir = run_dir / "regression"
    screenshot_dirs = sorted(diff_dir.glob("attempt-*/diff")) if diff_dir.exists() else []
    if screenshot_dirs:
        lines.extend(["", "Screenshot diffs (on disk)", f"  {screenshot_dirs[-1]}"])

    check_lines: list[str] = []
    for check in regression.get("checks") or []:
        name = check.get("name") or "check"
        check_lines.append(f"  • {name}: {_pass_fail(check.get('status'))}")
    if check_lines:
        lines.extend(["", "Regression checks", *check_lines])

    return "\n".join(lines)


def run_desktop(config_path: str) -> int:
    try:
        from PySide6.QtCore import Qt, QProcess, QProcessEnvironment, QTimer
        from PySide6.QtGui import QAction, QFont, QIcon, QPixmap, QTextCursor
        from PySide6.QtWidgets import (
            QApplication,
            QHBoxLayout,
            QLabel,
            QListWidget,
            QListWidgetItem,
            QMainWindow,
            QMessageBox,
            QMenu,
            QPushButton,
            QSplitter,
            QSystemTrayIcon,
            QTextEdit,
            QToolButton,
            QVBoxLayout,
            QWidget,
        )
    except ImportError as exc:
        raise RuntimeError('Install desktop extras: pip install -e ".[desktop]"') from exc

    config = AnalyzerConfig.load(config_path)
    RUN_ID_ROLE = Qt.ItemDataRole.UserRole

    class Window(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Frontend API Adaptation Assistant")
            self.resize(1220, 800)
            self._rows_by_id: dict[str, dict[str, Any]] = {}
            self._auto_select_pending = False
            self._quitting = False

            self.monitor = QProcess(self)
            self.monitor.setProcessChannelMode(QProcess.MergedChannels)
            self.monitor.readyReadStandardOutput.connect(self._read_monitor)
            self.monitor.finished.connect(self._on_monitor_finished)

            root = QWidget()
            self.setCentralWidget(root)
            outer = QVBoxLayout(root)

            header = QHBoxLayout()
            self.project_label = QLabel(f"Project: {config.project_name}")
            self.project_label.setStyleSheet("font-weight: 600;")
            self.status = QLabel("Watching: Off")
            self.start_button = QPushButton("Start watching")
            self.stop_button = QPushButton("Stop")
            self.stop_button.setEnabled(False)
            self.start_button.clicked.connect(self.start_monitor)
            self.stop_button.clicked.connect(self.stop_monitor)
            header.addWidget(self.project_label)
            header.addStretch(1)
            header.addWidget(self.status)
            header.addWidget(self.start_button)
            header.addWidget(self.stop_button)
            outer.addLayout(header)

            splitter = QSplitter()
            left = QWidget()
            left_layout = QVBoxLayout(left)
            left_layout.setContentsMargins(0, 0, 0, 0)
            left_layout.addWidget(QLabel("Changes"))
            self.runs = QListWidget()
            self.runs.currentItemChanged.connect(self._on_run_selected)
            left_layout.addWidget(self.runs, 1)
            self.refresh_button = QPushButton("Refresh")
            self.refresh_button.clicked.connect(lambda: self.refresh_runs(force_labels=True))
            left_layout.addWidget(self.refresh_button)
            splitter.addWidget(left)

            right = QWidget()
            right_layout = QVBoxLayout(right)
            right_layout.setContentsMargins(0, 0, 0, 0)
            right_layout.addWidget(QLabel("Review"))
            self.summary = QTextEdit()
            self.summary.setReadOnly(True)
            self.summary.setMaximumHeight(280)
            right_layout.addWidget(self.summary)
            right_layout.addWidget(QLabel("Proposed code changes"))
            self.diff_view = QTextEdit()
            self.diff_view.setReadOnly(True)
            mono = QFont("Consolas")
            mono.setStyleHint(QFont.StyleHint.Monospace)
            mono.setPointSize(10)
            self.diff_view.setFont(mono)
            right_layout.addWidget(self.diff_view, 1)

            buttons = QHBoxLayout()
            self.decline_button = QPushButton("Reject fix")
            self.accept_button = QPushButton("Accept fix")
            self.accept_button.setDefault(True)
            self.accept_button.setStyleSheet("font-weight: 600; padding: 8px 16px;")
            self.decline_button.setStyleSheet("padding: 8px 16px;")
            self.accept_button.clicked.connect(self.accept_current)
            self.decline_button.clicked.connect(self.decline_current)
            buttons.addStretch(1)
            buttons.addWidget(self.decline_button)
            buttons.addWidget(self.accept_button)
            right_layout.addLayout(buttons)
            splitter.addWidget(right)
            splitter.setStretchFactor(0, 0)
            splitter.setStretchFactor(1, 1)
            splitter.setSizes([340, 860])
            outer.addWidget(splitter, 1)

            self.activity_toggle = QToolButton()
            self.activity_toggle.setText("Show background activity")
            self.activity_toggle.setCheckable(True)
            self.activity_toggle.setChecked(False)
            self.activity_toggle.toggled.connect(self._toggle_activity)
            outer.addWidget(self.activity_toggle)
            self.log = QTextEdit()
            self.log.setReadOnly(True)
            self.log.setMaximumHeight(180)
            self.log.setVisible(False)
            outer.addWidget(self.log)

            self.timer = QTimer(self)
            self.timer.timeout.connect(self.refresh_runs)
            self.timer.start(2000)
            self.refresh_runs(force_labels=True)
            self._update_action_buttons()

            self.tray = QSystemTrayIcon(self)
            icon = QIcon.fromTheme("applications-system")
            if icon.isNull():
                pixmap = QPixmap(32, 32)
                pixmap.fill(Qt.GlobalColor.darkCyan)
                icon = QIcon(pixmap)
            self.tray.setIcon(icon)
            self.setWindowIcon(icon)
            self.tray.setToolTip("Frontend API Adaptation Assistant")
            menu = QMenu()
            show_action = QAction("Show", self)
            show_action.triggered.connect(self._show_window)
            start_action = QAction("Start watching", self)
            start_action.triggered.connect(self.start_monitor)
            quit_action = QAction("Quit", self)
            quit_action.triggered.connect(self.quit_app)
            menu.addAction(show_action)
            menu.addAction(start_action)
            menu.addSeparator()
            menu.addAction(quit_action)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(self._on_tray_activated)
            self.tray.show()

            # Auto-start watching so the proxy on :8080 is ready before proxied Edge.
            QTimer.singleShot(0, self.start_monitor)

        def _toggle_activity(self, checked: bool) -> None:
            self.log.setVisible(checked)
            self.activity_toggle.setText(
                "Hide background activity" if checked else "Show background activity"
            )

        def _show_window(self) -> None:
            self.showNormal()
            self.raise_()
            self.activateWindow()

        def _on_tray_activated(self, reason) -> None:
            if reason == QSystemTrayIcon.ActivationReason.Trigger:
                self._show_window()

        def _on_monitor_finished(self, *_args) -> None:
            if not self._quitting:
                self.status.setText("Watching: Off")
                self.start_button.setEnabled(True)
                self.stop_button.setEnabled(False)

        def start_monitor(self) -> None:
            if self.monitor.state() != QProcess.NotRunning:
                return
            # Windows GUI launches often inherit a PATH without mitmdump.
            import os

            env = QProcessEnvironment.systemEnvironment()
            try:
                import winreg

                def _read_path(root, subkey: str) -> str:
                    try:
                        with winreg.OpenKey(root, subkey) as key:
                            value, _ = winreg.QueryValueEx(key, "Path")
                            return value or ""
                    except OSError:
                        return ""

                machine_path = _read_path(
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
                )
                user_path = _read_path(winreg.HKEY_CURRENT_USER, "Environment")
                current = os.environ.get("Path") or os.environ.get("PATH") or ""
                merged = ";".join(part for part in (machine_path, user_path, current) if part)
                if merged:
                    env.insert("Path", merged)
                    env.insert("PATH", merged)
            except Exception:
                pass
            env.insert("PYTHONUNBUFFERED", "1")
            self.monitor.setProcessEnvironment(env)

            self.monitor.setProgram(sys.executable)
            self.monitor.setArguments(["-m", "frontend_analyzer.cli", "monitor", "--config", config_path])
            self.monitor.start()
            self.status.setText("Watching: On")
            self.start_button.setEnabled(False)
            self.stop_button.setEnabled(True)

        def stop_monitor(self) -> None:
            if self.monitor.state() != QProcess.NotRunning:
                self.monitor.terminate()
                if not self.monitor.waitForFinished(3000):
                    self.monitor.kill()
                    self.monitor.waitForFinished(2000)
            self.status.setText("Watching: Off")
            self.start_button.setEnabled(True)
            self.stop_button.setEnabled(False)

        def quit_app(self) -> None:
            self._quitting = True
            self.stop_monitor()
            self.tray.hide()
            QApplication.instance().quit()

        def _read_monitor(self) -> None:
            data = bytes(self.monitor.readAllStandardOutput()).decode("utf-8", errors="replace")
            self.log.moveCursor(QTextCursor.MoveOperation.End)
            self.log.insertPlainText(data)
            lower = data.lower()
            if "ready for developer review" in lower:
                self.tray.showMessage(
                    "A fix is ready",
                    "Open the assistant window and Accept or Reject the suggested fix.",
                )
                self._auto_select_pending = True
                self.refresh_runs(force_labels=True)
                self._show_window()

        def _review_ready(self, run_id: str) -> bool:
            return (config.run_path / run_id / "review_bundle.json").exists()

        def refresh_runs(self, force_labels: bool = False) -> None:
            selected_id = self.current_run_id()
            db = AnalyzerDatabase(config.db_path)
            try:
                rows = db.list_runs(100)
            finally:
                db.close()

            self._rows_by_id = {r["run_id"]: r for r in rows}
            labels: list[tuple[str, str, bool]] = []
            for row in rows:
                run_id = row["run_id"]
                ready = self._review_ready(run_id)
                friendly = _friendly_status(row, ready)
                endpoint = row.get("endpoint") or ""
                labels.append((run_id, f"{friendly}  ·  {endpoint or 'API change'}  ·  {run_id}", ready))

            current_labels = [
                (self.runs.item(i).data(RUN_ID_ROLE), self.runs.item(i).text())
                for i in range(self.runs.count())
            ]
            new_labels = [(run_id, text) for run_id, text, _ready in labels]
            if force_labels or current_labels != new_labels:
                self.runs.blockSignals(True)
                self.runs.clear()
                for run_id, text, ready in labels:
                    item = QListWidgetItem(text)
                    item.setData(RUN_ID_ROLE, run_id)
                    if ready and _needs_decision(self._rows_by_id[run_id], ready):
                        font = item.font()
                        font.setBold(True)
                        item.setFont(font)
                    self.runs.addItem(item)
                self.runs.blockSignals(False)

                target_id = selected_id
                if self._auto_select_pending:
                    for run_id, _text, ready in labels:
                        if _needs_decision(self._rows_by_id[run_id], ready):
                            target_id = run_id
                            break
                    self._auto_select_pending = False

                if target_id:
                    for i in range(self.runs.count()):
                        if self.runs.item(i).data(RUN_ID_ROLE) == target_id:
                            self.runs.setCurrentRow(i)
                            break
                elif self.runs.count():
                    self.runs.setCurrentRow(0)

            self._on_run_selected(self.runs.currentItem(), None)

        def current_run_id(self) -> str | None:
            item = self.runs.currentItem()
            if not item:
                return None
            return item.data(RUN_ID_ROLE)

        def _on_run_selected(self, current: QListWidgetItem | None, _previous) -> None:
            run_id = current.data(RUN_ID_ROLE) if current else None
            if not run_id:
                self.summary.setPlainText("Select a change on the left to review it.")
                self.diff_view.clear()
                self._update_action_buttons()
                return

            row = self._rows_by_id.get(run_id)
            run_dir = config.run_path / run_id
            review_path = run_dir / "review_bundle.json"
            patch_path = run_dir / "patch.diff"
            bundle = None
            if review_path.exists():
                try:
                    bundle = json.loads(review_path.read_text(encoding="utf-8"))
                except Exception as exc:
                    self.summary.setPlainText(f"Could not read review bundle:\n{exc}")
                    self.diff_view.clear()
                    self._update_action_buttons()
                    return

            self.summary.setPlainText(_build_summary_text(run_id, row, bundle, run_dir))
            if patch_path.exists():
                self.diff_view.setPlainText(patch_path.read_text(encoding="utf-8"))
            elif bundle is not None:
                self.diff_view.setPlainText("No patch.diff file is available for this run.")
            else:
                self.diff_view.setPlainText("Patch will appear here when the run finishes.")
            self._update_action_buttons()

        def _update_action_buttons(self) -> None:
            run_id = self.current_run_id()
            if not run_id:
                self.accept_button.setEnabled(False)
                self.decline_button.setEnabled(False)
                return
            row = self._rows_by_id.get(run_id) or {}
            ready = self._review_ready(run_id)
            can_decide = _needs_decision(row, ready)
            self.accept_button.setEnabled(can_decide)
            self.decline_button.setEnabled(can_decide)

        def accept_current(self) -> None:
            run_id = self.current_run_id()
            if not run_id:
                return
            review_path = config.run_path / run_id / "review_bundle.json"
            if not review_path.exists():
                QMessageBox.information(
                    self,
                    "Still working",
                    "This change is not ready yet. Wait until status is “Needs your decision.”",
                )
                return
            try:
                bundle = json.loads(review_path.read_text(encoding="utf-8"))
            except Exception as exc:
                QMessageBox.critical(self, "Cannot accept", _plain_error(exc))
                return

            files = bundle.get("changed_files") or []
            file_lines = "\n".join(f"  • {path}" for path in files) if files else "  (unknown)"
            confirm = QMessageBox.question(
                self,
                "Accept this fix?",
                "This will update the following files in your project:\n\n"
                f"{file_lines}\n\n"
                "Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if confirm != QMessageBox.StandardButton.Yes:
                return

            try:
                updated = ReviewManager(config).accept(run_id)
            except Exception as exc:
                QMessageBox.critical(self, "Cannot accept", _plain_error(exc))
                return

            self.tray.showMessage("Accepted", "Project files were updated with the suggested fix.")
            QMessageBox.information(
                self,
                "Accepted",
                "Updated:\n" + ("\n".join(updated) if updated else "(no files listed)"),
            )
            self.refresh_runs(force_labels=True)

        def decline_current(self) -> None:
            run_id = self.current_run_id()
            if not run_id:
                return
            confirm = QMessageBox.question(
                self,
                "Reject this fix?",
                "Your project files will stay unchanged.\n\nReject this suggested fix?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if confirm != QMessageBox.StandardButton.Yes:
                return
            try:
                ReviewManager(config).decline(run_id)
            except Exception as exc:
                QMessageBox.critical(self, "Cannot reject", _plain_error(exc))
                return
            self.tray.showMessage("Rejected", "No project files were changed.")
            QMessageBox.information(
                self,
                "Rejected",
                "The suggested fix was rejected. Your project files were not changed.",
            )
            self.refresh_runs(force_labels=True)

        def closeEvent(self, event) -> None:
            if self._quitting:
                event.accept()
                return
            # Keep assistant available in the system tray.
            event.ignore()
            self.hide()
            self.tray.showMessage(
                "Assistant still running",
                "The development-time assistant is available in the system tray. Use Quit there to exit.",
            )

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    window = Window()
    window.show()
    return app.exec()
