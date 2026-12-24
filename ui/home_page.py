"""Home page: shows saved servers and Add Server button."""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QFrame, QInputDialog, QLineEdit,
    QDialog, QFormLayout, QTabWidget, QMessageBox, QScrollArea,
    QStackedWidget, QSizePolicy, QFileDialog, QCheckBox
)
from PySide6.QtCore import Qt, QSize, QTimer, Signal
from PySide6.QtGui import QFont, QColor, QIcon, QPixmap, QPainter, QPainterPath, QPen
from .style import BG_SECONDARY, BG_TERTIARY, ACCENT, ACCENT_DIM, TEXT, TEXT_DIM, BORDER, RED
from teamtalk_link import TTLink, TTLinkError
from list_sync import ensure_monitor_for_server
from bearware_login import is_web_login
from .i18n import tr


class AddServerDialog(QDialog):
    def __init__(self, parent=None, entry=None):
        super().__init__(parent)
        self._settings_store = getattr(getattr(parent, "main_window", None), "settings_store", None)
        self.setWindowTitle(tr(self._settings_store, "Edit Server" if entry else "Add Server"))
        self.setAccessibleDescription("Edit saved TeamTalk server" if entry else tr(self._settings_store, "Dialog to add a new TeamTalk5 server"))
        self.setMinimumWidth(420)
        self.setModal(True)
        self.result_data = None
        self._editing = entry is not None

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        tabs = QTabWidget()
        tab_link = QWidget()
        tab_manual = QWidget()

        # TT Link tab
        link_layout = QVBoxLayout(tab_link)
        link_layout.setSpacing(10)
        link_label = QLabel(tr(self._settings_store, "Paste a TeamTalk link:"))
        link_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px;")
        self.link_input = QLineEdit()
        self.link_input.setPlaceholderText("tt://host:port/channel")
        self.link_input.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 6px 10px;")
        self.link_input.setAccessibleName("TeamTalk Link")
        self.link_input.setAccessibleDescription(tr(self._settings_store, "Paste a TeamTalk link:"))
        hint = QLabel(tr(self._settings_store, "Format: tt://host:port/channel  or  teamtalk://host:port/channel"))
        hint.setStyleSheet(f"color: #555; font-size: 11px;")
        hint.setWordWrap(True)
        link_layout.addWidget(link_label)
        link_layout.addWidget(self.link_input)
        link_layout.addWidget(hint)
        link_layout.addStretch()
        self.link_input.returnPressed.connect(self._on_save)

        # Manual tab
        manual_layout = QFormLayout(tab_manual)
        manual_layout.setSpacing(10)
        self.name_input = QLineEdit()
        self.host_input = QLineEdit()
        self.tcp_input = QLineEdit("10333")
        self.udp_input = QLineEdit("10333")
        self.user_input = QLineEdit()
        self.pass_input = QLineEdit()
        self.pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.chan_input = QLineEdit()

        for w in [self.name_input, self.host_input, self.tcp_input, self.udp_input,
                  self.user_input, self.pass_input, self.chan_input]:
            w.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 6px 10px;")

        self.name_input.setAccessibleName(tr(self._settings_store, "Server Name"))
        self.host_input.setAccessibleName(tr(self._settings_store, "Host Address"))
        self.tcp_input.setAccessibleName(tr(self._settings_store, "TCP Port"))
        self.udp_input.setAccessibleName(tr(self._settings_store, "UDP Port"))
        self.user_input.setAccessibleName(tr(self._settings_store, "Username"))
        self.pass_input.setAccessibleName(tr(self._settings_store, "Password"))
        self.pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.chan_input.setAccessibleName(tr(self._settings_store, "Channel Path"))

        manual_layout.addRow(tr(self._settings_store, "Name:"), self.name_input)
        manual_layout.addRow(tr(self._settings_store, "Host:"), self.host_input)
        manual_layout.addRow(tr(self._settings_store, "TCP Port:"), self.tcp_input)
        manual_layout.addRow(tr(self._settings_store, "UDP Port:"), self.udp_input)
        self.web = QCheckBox("Use &BearWare.dk WebLogin")
        self.web.setAccessibleDescription("Use the BearWare.dk account for this server. Manage the account below or sign in when connecting.")
        self.independent = getattr(getattr(parent, "main_window", None), "independent", False)
        if self.independent:
            self.encrypted = QCheckBox("Use encrypted TeamTalk connection (&TLS)")
            manual_layout.addRow(self.encrypted)
            manual_layout.addRow(self.web)
            self.web.toggled.connect(self._web_changed)
            self.user_input.editingFinished.connect(self._check_web_username)
        manual_layout.addRow(tr(self._settings_store, "Username:"), self.user_input)
        manual_layout.addRow(tr(self._settings_store, "Password:"), self.pass_input)
        self.manual_layout = manual_layout
        if self.independent:
            self.web_status = QLabel()
            self.web_status.setTextFormat(Qt.TextFormat.PlainText)
            self.web_status.setWordWrap(True)
            self.web_manage = QPushButton("Manage BearWare.dk &account")
            self.web_manage.clicked.connect(self._manage_web_account)
            manual_layout.addRow(self.web_status)
            manual_layout.addRow(self.web_manage)
        manual_layout.addRow(tr(self._settings_store, "Channel:"), self.chan_input)

        if entry is None:
            tabs.addTab(tab_link, tr(self._settings_store, "Join Using TT Link"))
        tabs.addTab(tab_manual, tr(self._settings_store, "Join By Adding Server Information"))
        layout.addWidget(tabs)
        if entry is not None:
            self.name_input.setText(entry.name)
            self.host_input.setText(entry.host)
            self.tcp_input.setText(str(entry.tcp_port))
            self.udp_input.setText(str(entry.udp_port))
            self.chan_input.setText(entry.channel)
            if self.independent:
                self.encrypted.setChecked(entry.encrypted)
            if self.independent and is_web_login(entry.username):
                self.web.setChecked(True)
            else:
                self.user_input.setText(entry.username)
                self.pass_input.setText(entry.password)
        if self.independent:
            self._web_changed()

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton(tr(self._settings_store, "Cancel"))
        cancel_btn.setAccessibleName(tr(self._settings_store, "Cancel"))
        cancel_btn.setAccessibleDescription(tr(self._settings_store, "Cancel adding a server"))
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton(tr(self._settings_store, "Save"))
        save_btn.setAccessibleName(tr(self._settings_store, "Save Server"))
        save_btn.setAccessibleDescription(tr(self._settings_store, "Save the server configuration"))
        save_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 20px;")
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)
        order = [self.name_input, self.host_input, self.tcp_input, self.udp_input]
        if self.independent:
            order.extend([self.encrypted, self.web])
        order.extend([self.user_input, self.pass_input])
        if self.independent:
            order.append(self.web_manage)
        order.extend([self.chan_input, cancel_btn, save_btn])
        for first, second in zip(order, order[1:]):
            self.setTabOrder(first, second)

    def _check_web_username(self):
        if is_web_login(self.user_input.text()):
            self.user_input.clear()
            self.web.setChecked(True)

    def _web_changed(self):
        web = self.web.isChecked()
        self.user_input.setEnabled(not web)
        self.pass_input.setEnabled(not web)
        self.manual_layout.setRowVisible(self.user_input, not web)
        self.manual_layout.setRowVisible(self.pass_input, not web)
        self.manual_layout.setRowVisible(self.web_status, web)
        self.manual_layout.setRowVisible(self.web_manage, web)
        if web:
            self.pass_input.clear()
            self._refresh_web_status()
        else:
            self.web.setAccessibleDescription("Use the BearWare.dk account for this server.")

    def _refresh_web_status(self):
        import bearware_store
        from bearware_login import WebLoginError
        try:
            account = bearware_store.load()
            if account:
                status = f"Remembered BearWare.dk account: {account.username}"
                account.clear()
            else:
                status = "No BearWare.dk account remembered. Sign in here or when you connect."
        except WebLoginError as exc:
            status = str(exc)
        self.web_status.setText(status)
        self.web_manage.setAccessibleDescription(status)
        self.web.setAccessibleDescription(status)

    def _manage_web_account(self):
        from .bearware_dialog import BearWareSettings
        dialog = QDialog(self)
        dialog.setWindowTitle("BearWare.dk account")
        body = QVBoxLayout(dialog)
        body.addWidget(BearWareSettings(self.parent().main_window))
        close = QPushButton("Close")
        close.clicked.connect(dialog.accept)
        body.addWidget(close)
        dialog.exec()
        dialog.deleteLater()
        self._refresh_web_status()
        self.activateWindow()
        self.web_manage.setFocus()

    def _on_save(self):
        link_text = "" if self._editing else self.link_input.text().strip()
        if link_text:
            link = None
            try:
                link = TTLink.parse(link_text)
            except TTLinkError:
                # If the link has no scheme, try prepending tt://
                if not link_text.lower().startswith(("tt://", "teamtalk://")):
                    try:
                        link = TTLink.parse("tt://" + link_text)
                    except TTLinkError:
                        pass
            if link is None:
                QMessageBox.warning(self, tr(self._settings_store, "Invalid Link"),
                                    tr(self._settings_store, "Not a valid TeamTalk link."))
                return
            self.result_data = {
                "name": link.host,
                "host": link.host,
                "tcp_port": int(link.tcp_port),
                "udp_port": int(link.udp_port),
                "username": link.username,
                "password": link.password,
                "channel": link.channel,
                "encrypted": link.encrypted,
            }
        else:
            host = self.host_input.text().strip()
            if not host:
                QMessageBox.warning(self, tr(self._settings_store, "Missing Host"), tr(self._settings_store, "Please enter a host address."))
                return
            self.result_data = {
                "name": self.name_input.text().strip() or host,
                "host": host,
                "tcp_port": int(self.tcp_input.text() or "10333"),
                "udp_port": int(self.udp_input.text() or "10333"),
                "username": self.user_input.text().strip(),
                "password": self.pass_input.text(),
                "channel": self.chan_input.text().strip(),
                "encrypted": self.independent and self.encrypted.isChecked(),
            }
        if self.independent and ((not link_text and self.web.isChecked()) or is_web_login(self.result_data["username"])):
            self.result_data.update(username="bearware", password="")
        self.accept()


class TTDropButton(QPushButton):
    """Button that accepts a clicked file choice or a dragged .tt file."""
    fileDropped = Signal(str)

    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path:
                event.acceptProposedAction()
                self.fileDropped.emit(path)
                return
        super().dropEvent(event)


class ImportTTDialog(QDialog):
    """Dialog to select a TeamTalk .tt file, by clicking or dragging it here."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._settings_store = getattr(getattr(parent, "main_window", None), "settings_store", None)
        self.setWindowTitle(tr(self._settings_store, "Import TT File"))
        self.setAccessibleDescription(tr(self._settings_store, "Select a TeamTalk .tt file to import a server"))
        self.setMinimumWidth(420)
        self.setModal(True)
        self.selected_path = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        prompt = tr(self._settings_store, "Click Here to Select a tt file or drag your tt file here.")
        self.drop_btn = TTDropButton(prompt)
        self.drop_btn.setMinimumHeight(120)
        self.drop_btn.setAccessibleName(prompt)
        self.drop_btn.setAccessibleDescription(prompt)
        self.drop_btn.setStyleSheet(
            f"QPushButton {{ background: {BG_TERTIARY}; color: {TEXT}; border: 2px dashed {BORDER}; "
            "border-radius: 8px; padding: 16px; font-size: 13px; }"
            f"QPushButton:hover {{ border-color: {ACCENT}; color: {ACCENT}; }}")
        self.drop_btn.clicked.connect(self._pick_file)
        self.drop_btn.fileDropped.connect(self._accept_path)
        layout.addWidget(self.drop_btn)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton(tr(self._settings_store, "Cancel"))
        cancel_btn.setAccessibleName(tr(self._settings_store, "Cancel"))
        cancel_btn.setAccessibleDescription(tr(self._settings_store, "Close without importing a .tt file"))
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

    def _pick_file(self):
        path, _filter = QFileDialog.getOpenFileName(
            self, tr(self._settings_store, "Select .tt file (TeamTalk connection/bookmark file)"),
            "", "TeamTalk files (*.tt);;All files (*.*)")
        if path:
            self._accept_path(path)

    def _accept_path(self, path):
        path = str(path or "").strip()
        if not path:
            return
        self.selected_path = path
        self.accept()


class ChatBubble(QWidget):
    """iMessage-style chat bubble with a small tail."""

    def __init__(self, text, is_me, sender="", parent=None):
        super().__init__(parent)
        self.is_me = bool(is_me)
        self.label = QLabel(text, self)
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.label.setMaximumWidth(500)
        self.label.setStyleSheet("QLabel { background: transparent; color: #ffffff; font-size: 13px; }")
        self.label.setAccessibleName(("You: " if is_me else (sender or "Them") + ": ") + text)
        self.setAccessibleName(self.label.accessibleName())
        layout = QHBoxLayout(self)
        if is_me:
            layout.setContentsMargins(14, 8, 24, 8)
        else:
            layout.setContentsMargins(24, 8, 14, 8)
        layout.addWidget(self.label)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)

    def paintEvent(self, event):
        from PySide6.QtGui import QPolygonF
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor("#0a84ff" if self.is_me else "#3e3e42")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        w, h = self.width(), self.height()
        tail = 10
        if self.is_me:
            rect = self.rect().adjusted(0, 0, -tail, 0)
            path = QPainterPath()
            path.addRoundedRect(rect, 18, 18)
            path.addPolygon(self._tail_polygon(w - 12, h - 10, w - 1, h - 4, w - 12, h - 1))
        else:
            rect = self.rect().adjusted(tail, 0, 0, 0)
            path = QPainterPath()
            path.addRoundedRect(rect, 18, 18)
            path.addPolygon(self._tail_polygon(11, h - 10, 1, h - 4, 11, h - 1))
        painter.drawPath(path)
        painter.end()

    @staticmethod
    def _tail_polygon(x1, y1, x2, y2, x3, y3):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QPolygonF
        return QPolygonF([QPointF(x1, y1), QPointF(x2, y2), QPointF(x3, y3)])


class HomePage(QWidget):
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self._view_mode = "servers"
        self._active_conversation = None
        self._chat_online = False
        self._conversation_drafts = {}
        self.setAccessibleName(tr(self.main_window.settings_store, "Home Page"))
        self.setAccessibleDescription(tr(self.main_window.settings_store, "Server list and navigation home page"))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Far-left rail: app icon, Servers (top), DMs (bottom)
        self.icon_bar = icon_bar = QFrame()
        icon_bar.setAccessibleName("Navigation")
        icon_bar.setParent(self)
        icon_bar.setFixedWidth(72)
        icon_bar.setStyleSheet(f"background: {BG_SECONDARY}; border-right: 1px solid {BORDER};")
        icon_layout = QVBoxLayout(icon_bar)
        icon_layout.setContentsMargins(0, 12, 0, 12)
        icon_layout.setSpacing(10)
        icon_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        app_btn = QPushButton("C")
        app_btn.setFixedSize(48, 48)
        app_btn.setAccessibleName("ColliderTalk")
        app_btn.setAccessibleDescription(tr(self.main_window.settings_store, "ColliderTalk application icon"))
        app_btn.installEventFilter(self)
        app_btn.setStyleSheet(f"""
            QPushButton {{
                background: {ACCENT}; color: #000; font-size: 18px; font-weight: bold;
                border-radius: 24px;
            }}
            QPushButton:hover {{ border-radius: 16px; }}
        """)
        app_btn.clicked.connect(self._show_servers)
        icon_layout.addWidget(app_btn, alignment=Qt.AlignmentFlag.AlignHCenter)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {BORDER};")
        icon_layout.addWidget(sep)

        self.servers_btn = QPushButton("S")
        self.servers_btn.setFixedSize(48, 48)
        self.servers_btn.setAccessibleName(tr(self.main_window.settings_store, "Servers"))
        self.servers_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Show your saved servers"))
        self.servers_btn.setToolTip(tr(self.main_window.settings_store, "Servers"))
        self.servers_btn.installEventFilter(self)
        self.servers_btn.clicked.connect(self._show_servers)
        icon_layout.addWidget(self.servers_btn, alignment=Qt.AlignmentFlag.AlignHCenter)

        self.current_btn = QPushButton()
        self.current_btn.setFixedSize(48, 48)
        self.current_btn.installEventFilter(self)
        self.current_btn.clicked.connect(self._return_to_call)
        self.current_btn.hide()
        icon_layout.addWidget(self.current_btn, alignment=Qt.AlignmentFlag.AlignHCenter)
        icon_layout.addStretch(1)

        self.dms_btn = QPushButton("D")
        self.dms_btn.setFixedSize(48, 48)
        self.dms_btn.setAccessibleName(tr(self.main_window.settings_store, "Direct Messages"))
        self.dms_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Show TTCom users and direct messages"))
        self.dms_btn.setToolTip(tr(self.main_window.settings_store, "Direct Messages"))
        self.dms_btn.installEventFilter(self)
        self.dms_btn.clicked.connect(self._show_dms)
        icon_layout.addWidget(self.dms_btn, alignment=Qt.AlignmentFlag.AlignHCenter)


        # Middle column: servers list or TTCom users list
        middle = QFrame()
        middle.setFixedWidth(260)
        middle.setStyleSheet(f"background: {BG_SECONDARY}; border-right: 1px solid {BORDER};")
        mid_layout = QVBoxLayout(middle)
        mid_layout.setContentsMargins(0, 0, 0, 0)
        mid_layout.setSpacing(0)

        self.mid_header = QLabel("  ColliderTalk")
        self.mid_header.setFixedHeight(48)
        self.mid_header.setStyleSheet(f"font-weight: bold; font-size: 14px; border-bottom: 1px solid {BORDER}; color: {TEXT};")
        mid_layout.addWidget(self.mid_header)

        self.mid_stack = QStackedWidget()

        self.server_list_page = QWidget()
        sp_layout = QVBoxLayout(self.server_list_page)
        sp_layout.setContentsMargins(0, 0, 0, 0)
        sp_layout.setSpacing(0)
        self.server_list = QListWidget()
        self.server_list.setAccessibleName(tr(self.main_window.settings_store, "Saved Servers"))
        self.server_list.setAccessibleDescription(tr(self.main_window.settings_store, "Saved TeamTalk servers. Press Enter or double-click to connect."))
        self.server_list.setStyleSheet(f"""
            QListWidget {{
                background: transparent; border: none; outline: none;
                padding: 8px;
            }}
            QListWidget::item {{
                padding: 10px 12px; border-radius: 6px; margin: 2px 0;
                color: {TEXT};
            }}
            QListWidget::item:hover {{ background: {BG_TERTIARY}; }}
            QListWidget::item:selected {{ background: {BG_TERTIARY}; color: {ACCENT}; }}
        """)
        if getattr(self.main_window, "independent", False):
            self.server_list.setAccessibleDescription("Enter connects using the saved login method. F2 edits the selected server.")
            self.server_list.installEventFilter(self)
        self.server_list.itemActivated.connect(self._connect_selected)
        sp_layout.addWidget(self.server_list)
        self.mid_stack.addWidget(self.server_list_page)

        self.dm_list_page = QWidget()
        dp_layout = QVBoxLayout(self.dm_list_page)
        dp_layout.setContentsMargins(0, 0, 0, 0)
        dp_layout.setSpacing(0)
        self.ttcom_empty = QLabel()
        self.ttcom_empty.setWordWrap(True)
        self.ttcom_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ttcom_empty.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; padding: 24px 16px;")
        dp_layout.addWidget(self.ttcom_empty)

        self.ttcom_list = QListWidget()
        self.ttcom_list.setAccessibleName(tr(self.main_window.settings_store, "TTCom Users"))
        self.ttcom_list.setAccessibleDescription(tr(self.main_window.settings_store, "Users seen by connected monitors. Click a user to open a chat."))
        self.ttcom_list.setIconSize(QSize(32, 32))
        self.ttcom_list.setStyleSheet(f"""
            QListWidget {{
                background: transparent; border: none; outline: none;
                padding: 8px;
            }}
            QListWidget::item {{
                padding: 8px 10px; border-radius: 6px; margin: 2px 0;
                color: {TEXT};
            }}
            QListWidget::item:hover {{ background: {BG_TERTIARY}; }}
            QListWidget::item:selected {{ background: {BG_TERTIARY}; color: {ACCENT}; }}
        """)
        self.ttcom_list.itemClicked.connect(self._ttcom_item_clicked)
        self.ttcom_list.itemActivated.connect(self._ttcom_item_clicked)
        dp_layout.addWidget(self.ttcom_list, 1)
        self.mid_stack.addWidget(self.dm_list_page)
        mid_layout.addWidget(self.mid_stack, 1)

        layout.addWidget(middle)

        # Right: main content with top bar and stacked pages
        right = QFrame()
        right.setStyleSheet(f"background: {BG_SECONDARY};")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        topbar = QFrame()
        topbar.setFixedHeight(48)
        topbar.setStyleSheet(f"border-bottom: 1px solid {BORDER};")
        topbar_layout = QHBoxLayout(topbar)
        topbar_layout.setContentsMargins(16, 0, 16, 0)

        app_title = QLabel("ColliderTalk")
        app_title.setStyleSheet(f"font-weight: bold; font-size: 14px; color: {TEXT};")
        topbar_layout.addWidget(app_title)
        topbar_layout.addStretch()

        display_name = self.main_window.settings_store.get("display_name", "User")

        self.topbar_avatar = QLabel()
        self.topbar_name = QLabel(display_name)
        self._update_topbar_avatar(display_name)

        topbar_layout.addWidget(self.topbar_avatar)
        topbar_layout.addWidget(self.topbar_name)

        settings_btn = QPushButton(tr(self.main_window.settings_store, "Settings"))
        settings_btn.setAccessibleName(tr(self.main_window.settings_store, "Settings"))
        settings_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Open application settings"))
        settings_btn.installEventFilter(self)
        settings_btn.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; padding: 6px 12px;")
        settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        settings_btn.clicked.connect(lambda: self.main_window.navigate_settings("home"))
        topbar_layout.addWidget(settings_btn)

        new_window_btn = QPushButton(tr(self.main_window.settings_store, "New Window"))
        new_window_btn.setAccessibleName(tr(self.main_window.settings_store, "New Window"))
        new_window_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Open another ColliderTalk window"))
        new_window_btn.installEventFilter(self)
        new_window_btn.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; padding: 6px 12px;")
        new_window_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        new_window_btn.clicked.connect(self._open_new_window)
        topbar_layout.addWidget(new_window_btn)

        voice_effects_btn = QPushButton(tr(self.main_window.settings_store, "Voice Effects"))
        voice_effects_btn.setAccessibleName(tr(self.main_window.settings_store, "Voice Effects"))
        voice_effects_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Choose a voice effect for your microphone"))
        voice_effects_btn.installEventFilter(self)
        voice_effects_btn.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; padding: 6px 12px;")
        voice_effects_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        voice_effects_btn.clicked.connect(self._show_voice_effects)
        topbar_layout.addWidget(voice_effects_btn)

        right_layout.addWidget(topbar)

        self.right_stack = QStackedWidget()

        # Servers page
        self.servers_page = QWidget()
        content_layout = QVBoxLayout(self.servers_page)
        content_layout.setContentsMargins(32, 24, 32, 24)

        title = QLabel(tr(self.main_window.settings_store, "Your servers"))
        title.setStyleSheet(f"font-size: 20px; font-weight: bold; color: {TEXT};")
        content_layout.addWidget(title)

        subtitle = QLabel(tr(self.main_window.settings_store, "TeamTalk5 servers you've saved with ColliderTalk."))
        subtitle.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; margin-bottom: 8px;")
        content_layout.addWidget(subtitle)

        server_btn_row = QHBoxLayout()
        server_btn_row.setSpacing(8)
        add_server_btn = QPushButton(tr(self.main_window.settings_store, "+ Add Server"))
        add_server_btn.setAccessibleName(tr(self.main_window.settings_store, "Add Server"))
        add_server_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Dialog to add a new TeamTalk5 server"))
        add_server_btn.installEventFilter(self)
        add_server_btn.setStyleSheet(f"""
            QPushButton {{
                background: {ACCENT}; color: #000; font-weight: bold; font-size: 13px;
                padding: 8px 16px; border-radius: 6px;
            }}
            QPushButton:hover {{ background: {ACCENT_DIM}; }}
        """)
        add_server_btn.setFixedWidth(120)
        add_server_btn.clicked.connect(self._show_add_server)
        server_btn_row.addWidget(add_server_btn)

        import_tt_btn = QPushButton(tr(self.main_window.settings_store, "Import TT File"))
        import_tt_btn.setAccessibleName(tr(self.main_window.settings_store, "Import TT File"))
        import_tt_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Import a server from a TeamTalk .tt file"))
        import_tt_btn.installEventFilter(self)
        import_tt_btn.setStyleSheet(f"""
            QPushButton {{
                background: {BG_TERTIARY}; color: {TEXT}; font-weight: bold; font-size: 13px;
                padding: 8px 16px; border-radius: 6px; border: 1px solid {BORDER};
            }}
            QPushButton:hover {{ border-color: {ACCENT}; color: {ACCENT}; }}
        """)
        import_tt_btn.setFixedWidth(130)
        import_tt_btn.clicked.connect(self._show_import_tt)
        server_btn_row.addWidget(import_tt_btn)
        server_btn_row.addStretch(1)
        content_layout.addLayout(server_btn_row)

        self.server_scroll = QScrollArea()
        self.server_scroll.setWidgetResizable(True)
        self.server_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.server_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.server_scroll.setStyleSheet(f"""
            QScrollArea {{ background: transparent; border: none; }}
            QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
            QScrollBar::handle:vertical {{ background: #666; min-height: 32px; border-radius: 4px; }}
            QScrollBar::handle:vertical:hover {{ background: {ACCENT}; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        """)
        self.server_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.server_scroll.viewport().setStyleSheet("background: transparent;")
        self.server_scroll.setAccessibleName(tr(self.main_window.settings_store, "Your servers"))
        server_scroll_content = QWidget()
        server_scroll_content.setStyleSheet("background: transparent;")
        self.server_card_list = QVBoxLayout(server_scroll_content)
        self.server_card_list.setContentsMargins(0, 0, 8, 0)
        self.server_card_list.setSpacing(8)
        self.server_card_list.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
        self.server_scroll.setWidget(server_scroll_content)
        content_layout.addWidget(self.server_scroll, 1)

        self.right_stack.addWidget(self.servers_page)
        self.dm_page = self._build_dm_page()
        self.right_stack.addWidget(self.dm_page)
        right_layout.addWidget(self.right_stack, 1)
        layout.addWidget(right, 1)

        service = self._monitor_service()
        if service is not None:
            try:
                service.users_changed.connect(self._on_monitor_users_changed)
                service.status_changed.connect(self._on_monitor_status_changed)
                service.dm_changed.connect(self._on_ttcom_dm_changed)
            except Exception:
                pass

        self._update_rail_styles()
        self.refresh_servers()
        self.refresh_ttcom_users()

    # ------------------------------------------------------------------
    # DM page construction
    # ------------------------------------------------------------------
    def _make_send_icon(self, color):
        pm = QPixmap(24, 24)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(color))
        pen.setWidthF(2.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawLine(12, 19, 12, 6)
        painter.drawLine(7, 11, 12, 6)
        painter.drawLine(17, 11, 12, 6)
        painter.end()
        return QIcon(pm)

    def _build_dm_page(self):
        page = QFrame()
        page.setStyleSheet("background: #0b141a;")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        header = QFrame()
        header.setFixedHeight(56)
        header.setStyleSheet("background: #202c33; border-bottom: 1px solid #2a3942;")
        h = QHBoxLayout(header)
        h.setContentsMargins(16, 0, 16, 0)
        h.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.setContentsMargins(0, 0, 0, 0)
        self.chat_title = QLabel(tr(self.main_window.settings_store, "TTCom Direct Messages"))
        self.chat_title.setStyleSheet("color: #e9edef; font-weight: bold; font-size: 15px; background: transparent;")
        self.chat_subtitle = QLabel(tr(self.main_window.settings_store, "Select a TTCom user to open a chat."))
        self.chat_subtitle.setStyleSheet("color: #8696a0; font-size: 11px; background: transparent;")
        titles.addWidget(self.chat_title)
        titles.addWidget(self.chat_subtitle)
        h.addLayout(titles, 1)
        self.chat_archive_btn = QPushButton("Previous conversations", header)
        self.chat_archive_btn.clicked.connect(self._show_ttcom_history)
        self.chat_archive_btn.setEnabled(False)
        h.addWidget(self.chat_archive_btn)
        v.addWidget(header)

        self.chat_stack = QStackedWidget()

        self.chat_placeholder = QLabel(tr(
            self.main_window.settings_store,
            "Select a TTCom user to open a chat.\nTTCom users appear here when a monitor is connected and online."))
        self.chat_placeholder.setWordWrap(True)
        self.chat_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.chat_placeholder.setStyleSheet("color: #8696a0; font-size: 13px; background: #0b141a; padding: 40px;")
        self.chat_stack.addWidget(self.chat_placeholder)

        active = QWidget()
        av = QVBoxLayout(active)
        av.setContentsMargins(0, 0, 0, 0)
        av.setSpacing(0)

        self.chat_scroll = QScrollArea()
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.chat_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chat_scroll.setStyleSheet("QScrollArea { background: #0b141a; border: none; }")
        self.chat_messages_widget = QWidget()
        self.chat_messages_widget.setStyleSheet("background: #0b141a;")
        self.chat_messages_layout = QVBoxLayout(self.chat_messages_widget)
        self.chat_messages_layout.setContentsMargins(16, 14, 16, 14)
        self.chat_messages_layout.setSpacing(6)
        self.chat_scroll.setWidget(self.chat_messages_widget)
        av.addWidget(self.chat_scroll, 1)

        input_bar = QFrame()
        input_bar.setStyleSheet("background: #202c33; border-top: 1px solid #2a3942;")
        ib = QHBoxLayout(input_bar)
        ib.setContentsMargins(12, 10, 12, 10)
        ib.setSpacing(8)
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText(tr(self.main_window.settings_store, "Type a message..."))
        self.chat_input.setAccessibleName(tr(self.main_window.settings_store, "Message"))
        self.chat_input.setAccessibleDescription(tr(self.main_window.settings_store, "Type a direct message and press Enter to send"))
        self.chat_input.setMinimumHeight(40)
        self.chat_input.setStyleSheet(
            "QLineEdit { background: #2a3942; color: #e9edef; border: 1px solid #3b4a54; "
            "border-radius: 20px; padding: 8px 18px; font-size: 13px; }"
            "QLineEdit:focus { border-color: #0a84ff; }"
            "QLineEdit:disabled { color: #6b7b85; background: #202c33; }")
        self.chat_input.returnPressed.connect(self._send_chat_message)
        self.chat_send_btn = QPushButton()
        self.chat_send_btn.setFixedSize(40, 40)
        self.chat_send_btn.setIcon(self._make_send_icon("#ffffff"))
        self.chat_send_btn.setIconSize(QSize(20, 20))
        self.chat_send_btn.setAccessibleName(tr(self.main_window.settings_store, "Send Message"))
        self.chat_send_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Send the message to this TTCom user"))
        self.chat_send_btn.setToolTip(tr(self.main_window.settings_store, "Send"))
        self.chat_send_btn.setStyleSheet(
            "QPushButton { background: #0a84ff; border: none; border-radius: 20px; }"
            "QPushButton:hover { background: #2f96ff; }"
            "QPushButton:pressed { background: #0874df; }"
            "QPushButton:disabled { background: #2a3942; }")
        self.chat_send_btn.clicked.connect(self._send_chat_message)
        ib.addWidget(self.chat_input, 1)
        ib.addWidget(self.chat_send_btn)
        av.addWidget(input_bar)

        self.chat_stack.addWidget(active)
        v.addWidget(self.chat_stack, 1)
        self.chat_stack.setCurrentWidget(self.chat_placeholder)
        return page

    # ------------------------------------------------------------------
    # Rail / view switching
    # ------------------------------------------------------------------
    def _rail_button_style(self, active):
        if active:
            return f"""
                QPushButton {{
                    background: {ACCENT}; color: #000; font-size: 16px; font-weight: bold;
                    border-radius: 16px; border: none;
                }}
                QPushButton:hover {{ background: {ACCENT_DIM}; }}
            """
        return f"""
            QPushButton {{
                background: {BG_TERTIARY}; color: {TEXT_DIM}; font-size: 16px; font-weight: bold;
                border-radius: 24px; border: none;
            }}
            QPushButton:hover {{ background: {ACCENT}; color: #000; border-radius: 16px; }}
        """

    def _return_to_call(self):
        window = self.main_window
        if window.client:
            window.stack.setCurrentWidget(window.server_page)
            window.server_page.channel_sidebar.tree.setFocus()

    def _update_rail_styles(self, *_):
        window = self.main_window
        page = window.stack.currentWidget()
        self.icon_bar.setVisible(page is not window._settings_page)
        server = window._server_page
        active = bool(window.client and server and server.current_server)
        self.current_btn.setVisible(active)
        if active:
            entry = server.current_server
            name = entry.name or entry.host
            mic = server.control_bar.mic_btn.isChecked()
            label = "Return to " + name + (", microphone on" if mic else ", microphone muted")
            sharing = server.control_bar.share_btn.isChecked()
            camera = server.control_bar.camera_btn.isChecked()
            if sharing:
                label += ", screen sharing on"
            if camera:
                label += ", camera on"
            self.current_btn.setAccessibleName(label)
            self.current_btn.setToolTip(label)
            status = "Live" if sharing else "Cam" if camera else "Mic" if mic else name[:1].upper()
            self.current_btn.setText(status)
        self.current_btn.setStyleSheet(self._rail_button_style(active and page is server))
        self.servers_btn.setStyleSheet(self._rail_button_style(page is self and self._view_mode == "servers"))
        self.dms_btn.setStyleSheet(self._rail_button_style(page is self and self._view_mode == "dms"))
        for button in self.icon_bar.findChildren(QPushButton):
            if ":focus" not in button.styleSheet():
                button.setStyleSheet(button.styleSheet() + " QPushButton:focus { border: 3px solid #609fff; }")

    def _show_servers(self):
        self.main_window.stack.setCurrentWidget(self)
        self._view_mode = "servers"
        self.mid_header.setText("  ColliderTalk")
        self.mid_stack.setCurrentWidget(self.server_list_page)
        self.right_stack.setCurrentWidget(self.servers_page)
        self._update_rail_styles()
        self.refresh_servers()

    def _show_dms(self):
        self.main_window.stack.setCurrentWidget(self)
        self._view_mode = "dms"
        self.mid_header.setText("  " + tr(self.main_window.settings_store, "TTCom Users"))
        self.mid_stack.setCurrentWidget(self.dm_list_page)
        self.right_stack.setCurrentWidget(self.dm_page)
        self._update_rail_styles()
        self.refresh_ttcom_users()
        if self._active_conversation is None:
            self.chat_stack.setCurrentWidget(self.chat_placeholder)
        self._announce(tr(self.main_window.settings_store, "Direct Messages view"))

    # ------------------------------------------------------------------
    # Server list / cards
    # ------------------------------------------------------------------
    def _refresh_server_list(self):
        self.server_list.clear()

        while self.server_card_list.count():
            item = self.server_card_list.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        servers = self.main_window.server_store.servers
        if not servers:
            placeholder = QLabel(tr(self.main_window.settings_store, "No servers yet.\nAdd your first TeamTalk5 server with a TT link or by entering the connection details."))
            placeholder.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px; padding: 40px;")
            placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.server_card_list.addWidget(placeholder)
            self.server_card_list.addStretch()
            return

        for srv in servers:
            item = QListWidgetItem(srv.name or srv.host)
            if is_web_login(srv.username):
                item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{srv.name or srv.host}, BearWare.dk WebLogin")
            self.server_list.addItem(item)
            card = QFrame()
            card.setObjectName("serverCard")
            card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            card.setMinimumHeight(88)
            card.setStyleSheet(f"""
                QFrame#serverCard {{
                    background: {BG_TERTIARY}; border: 1px solid #3a3a3a;
                    border-radius: 8px;
                }}
                QFrame#serverCard:hover {{ border-color: {ACCENT}; }}
            """)
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(16, 12, 16, 12)

            info = QVBoxLayout()
            name_lbl = QLabel(srv.name or srv.host)
            name_lbl.setStyleSheet(f"background: transparent; border: none; font-weight: bold; font-size: 14px; color: #ffffff;")
            info.addWidget(name_lbl)

            detail = f"{srv.host}:{srv.tcp_port}"
            if srv.channel:
                detail += f"  \u2022  channel: {srv.channel}"
            if is_web_login(srv.username):
                detail += "  •  BearWare.dk WebLogin"
            elif srv.username:
                detail += f"  \u2022  user: {srv.username}"
            detail_lbl = QLabel(detail)
            detail_lbl.setStyleSheet("background: transparent; border: none; color: #ffffff; font-size: 11px;")
            info.addWidget(detail_lbl)

            if srv.last_connected:
                last_lbl = QLabel(tr(self.main_window.settings_store, "Last connected {value}", value=srv.last_connected))
                last_lbl.setStyleSheet("background: transparent; border: none; color: #ffffff; font-size: 10px;")
                info.addWidget(last_lbl)

            card_layout.addLayout(info, 1)

            btn_row = QHBoxLayout()
            btn_row.setSpacing(8)
            connect_btn = QPushButton(tr(self.main_window.settings_store, "Connect"))
            connect_btn.setAccessibleName(tr(self.main_window.settings_store, "Connect to {name}", name=srv.name or srv.host))
            connect_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Connect to server {name} at {host}:{port}", name=srv.name or srv.host, host=srv.host, port=srv.tcp_port))
            if is_web_login(srv.username):
                connect_btn.setAccessibleDescription(f"{connect_btn.accessibleDescription()}. Uses BearWare.dk WebLogin.")
            connect_btn.installEventFilter(self)
            connect_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; font-size: 12px; padding: 6px 16px;")
            connect_btn.clicked.connect(lambda checked, s=srv: self._connect_to(s))
            btn_row.addWidget(connect_btn)
            if getattr(self.main_window, "independent", False):
                edit_btn = QPushButton("Edit")
                edit_btn.setAccessibleName(f"Edit {srv.name or srv.host}")
                edit_btn.installEventFilter(self)
                edit_btn.clicked.connect(lambda checked, s=srv: self._edit_server(s))
                btn_row.addWidget(edit_btn)

            remove_btn = QPushButton(tr(self.main_window.settings_store, "Remove"))
            remove_btn.setAccessibleName(tr(self.main_window.settings_store, "Remove {name}", name=srv.name or srv.host))
            remove_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Remove server {name} from the list", name=srv.name or srv.host))
            remove_btn.installEventFilter(self)
            remove_btn.setStyleSheet(f"background: {RED}; color: white; font-weight: bold; font-size: 12px; padding: 6px 16px;")
            remove_btn.clicked.connect(lambda checked, s=srv: self._remove_server(s.id))
            btn_row.addWidget(remove_btn)

            card_layout.addLayout(btn_row)
            self.server_card_list.addWidget(card)
        self.server_card_list.addStretch()

    # ------------------------------------------------------------------
    # TTCom users / DMs
    # ------------------------------------------------------------------
    def _monitor_service(self):
        return getattr(self.main_window, "monitor_service", None)

    @staticmethod
    def _contact_key(contact):
        return (str(contact.get("monitor_id") or ""), str(contact.get("user_id") or ""),
                contact.get("connection_id"))

    def _make_initial_icon(self, text):
        label = (str(text or "").strip() or "?")[0].upper()
        pm = QPixmap(32, 32)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = ["#5865f2", "#3ba55d", "#faa61a", "#ed4245", "#00d4aa", "#eb459e"]
        color = QColor(colors[sum(ord(c) for c in str(text or "?")) % len(colors)])
        painter.setBrush(color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(1, 1, 30, 30)
        painter.setPen(QColor("#ffffff"))
        font = QFont()
        font.setBold(True)
        font.setPointSize(11)
        painter.setFont(font)
        painter.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, label)
        painter.end()
        return QIcon(pm)

    def refresh_ttcom_users(self):
        if not hasattr(self, "ttcom_list"):
            return
        previous_item = self.ttcom_list.currentItem()
        previous_contact = previous_item.data(Qt.ItemDataRole.UserRole) if previous_item else None
        previous_key = self._contact_key(previous_contact) if previous_contact else None
        self.ttcom_list.clear()
        service = self._monitor_service()
        any_online = bool(service and service.has_online_monitor())
        users = service.online_users() if service is not None else []

        if not any_online:
            self.ttcom_empty.setText(tr(
                self.main_window.settings_store,
                "No monitors connected.\nStart a monitor in Settings > Monitor to see TTCom users."))
            self.ttcom_empty.setVisible(True)
            self.ttcom_list.setVisible(False)
        elif not users:
            self.ttcom_empty.setText(tr(
                self.main_window.settings_store,
                "No TTCom users online.\nUsers appear here when they log in to your monitored servers."))
            self.ttcom_empty.setVisible(True)
            self.ttcom_list.setVisible(False)
        else:
            self.ttcom_empty.setVisible(False)
            self.ttcom_list.setVisible(True)
            active = self._active_conversation
            active_key = self._contact_key(active) if active else None
            active_found = None
            selected_item = None
            previous_item = None
            for user in users:
                key = self._contact_key(user)
                display = user.get("display_name") or user.get("username") or "User"
                item = QListWidgetItem(self._make_initial_icon(display), display)
                item.setData(Qt.ItemDataRole.UserRole, dict(user))
                item.setToolTip(f"@{user.get('username', '')} \u2014 {user.get('monitor_name', '')}")
                item.setData(Qt.ItemDataRole.AccessibleTextRole,
                             f"{display}, user {user.get('username', '')}, client {user.get('user_id', '')}, on {user.get('monitor_name', '')}")
                self.ttcom_list.addItem(item)
                if active_key is not None and key == active_key:
                    active_found = dict(user)
                    selected_item = item
                if previous_key is not None and key == previous_key:
                    previous_item = item
            if active is not None:
                if active_found is not None:
                    self._active_conversation = active_found
                    self._chat_online = True
                else:
                    self._chat_online = False
                self._update_chat_header()
            if previous_item is not None and self.ttcom_list.hasFocus():
                selected_item = previous_item
            elif selected_item is None:
                selected_item = previous_item
            if selected_item is not None:
                self.ttcom_list.setCurrentItem(selected_item)
        if self._active_conversation is not None:
            active_key = self._contact_key(self._active_conversation)
            online = active_key[2] and any(self._contact_key(u) == active_key
                         for u in users) if any_online else False
            self._chat_online = bool(online)
            self._update_chat_header()
        if self._active_conversation is not None and self._view_mode == "dms":
            self._chat_stack_show_active()

    def _chat_stack_show_active(self):
        if self._active_conversation is not None:
            self.chat_stack.setCurrentIndex(1)
        else:
            self.chat_stack.setCurrentWidget(self.chat_placeholder)

    def _ttcom_item_clicked(self, item):
        if item is None:
            return
        contact = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(contact, dict):
            self._open_conversation(contact)

    def open_ttcom_conversation(self, contact):
        """Switch to Direct Messages and open this user's chat."""
        if not isinstance(contact, dict) or not contact:
            return
        self._show_dms()
        self._open_conversation(contact)
        self.refresh_ttcom_users()

    def _open_conversation(self, contact):
        if self._active_conversation:
            self._conversation_drafts[self._contact_key(self._active_conversation)] = self.chat_input.text()
        self._active_conversation = dict(contact)
        key = self._contact_key(contact)
        self.chat_input.setText(self._conversation_drafts.get(key, ""))
        service = self._monitor_service()
        self._chat_online = bool(service and key[2] and any(self._contact_key(user) == key for user in service.online_users()))
        self.chat_stack.setCurrentIndex(1)
        self._update_chat_header()
        self._load_chat_messages()
        name = contact.get("display_name") or contact.get("username") or "user"
        self._announce(tr(self.main_window.settings_store, "Chat opened with {name}", name=name))
        if self._chat_online:
            self.chat_input.setFocus()

    def _update_chat_header(self):
        contact = self._active_conversation
        if not contact:
            return
        name = contact.get("display_name") or contact.get("username") or "User"
        sub = f"@{contact.get('username', '')}"
        if contact.get("user_id"):
            sub += f", client {contact['user_id']}"
        if contact.get("monitor_name"):
            sub += f"  \u2022  {contact.get('monitor_name')}"
        if not self._chat_online:
            sub += "  \u2022  " + tr(self.main_window.settings_store, "offline")
        self.chat_title.setText(name)
        self.chat_subtitle.setText(sub)
        self.chat_input.setEnabled(bool(self._chat_online))
        self.chat_send_btn.setEnabled(bool(self._chat_online))
        self.chat_archive_btn.setEnabled(True)
        if self._chat_online:
            self.chat_input.setPlaceholderText(tr(self.main_window.settings_store, "Type a message..."))
        else:
            self.chat_input.setPlaceholderText(tr(self.main_window.settings_store, "User is offline"))

    def _clear_chat_messages(self):
        while self.chat_messages_layout.count():
            item = self.chat_messages_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _load_chat_messages(self):
        contact = self._active_conversation
        if not contact:
            return
        self._clear_chat_messages()
        messages = []
        try:
            from backend.ttcom_dm_store import load_conversation
            if contact.get("connection_id"):
                messages = load_conversation(contact.get("monitor_id"), contact.get("username"), contact["connection_id"])
        except Exception:
            messages = []
        if not messages:
            empty = QLabel(tr(self.main_window.settings_store, "No messages yet. Say hello!"))
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #8696a0; font-size: 12px; background: transparent; padding: 20px;")
            self.chat_messages_layout.addWidget(empty)
        else:
            for msg in messages:
                self._add_chat_bubble(msg)
        self.chat_messages_layout.addStretch(1)
        QTimer.singleShot(0, self._scroll_chat_bottom)

    def _show_ttcom_history(self):
        contact = self._active_conversation
        if contact:
            from backend.ttcom_dm_store import conversations, load_key
            from .dm_history_dialog import show_history
            show_history(self, conversations(contact.get("monitor_id"), contact.get("username")), load_key)

    def _add_chat_bubble(self, msg):
        is_me = bool(msg.get("is_me"))
        text = str(msg.get("message") or "")
        sender = str(msg.get("sender") or "")
        bubble = ChatBubble(text, is_me, sender)
        bubble.setMaximumWidth(540)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        if is_me:
            row.addStretch(1)
            row.addWidget(bubble, 0, Qt.AlignmentFlag.AlignRight)
        else:
            row.addWidget(bubble, 0, Qt.AlignmentFlag.AlignLeft)
            row.addStretch(1)
        holder = QWidget()
        holder.setStyleSheet("background: transparent;")
        holder.setLayout(row)
        self.chat_messages_layout.addWidget(holder)

    def _scroll_chat_bottom(self):
        bar = self.chat_scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _send_chat_message(self):
        contact = self._active_conversation
        if not contact:
            return
        text = self.chat_input.text().strip()
        if not text:
            return
        service = self._monitor_service()
        if service is None or not self._chat_online:
            self._announce(tr(self.main_window.settings_store, "No monitor is connected. Message not sent."))
            return
        ok = service.send_ttcom_dm(
            contact.get("monitor_id"), contact.get("user_id"),
            contact.get("username"), contact.get("display_name") or contact.get("username"),
            text, contact.get("connection_id"))
        if not ok:
            self._announce(tr(self.main_window.settings_store, "Could not send message. The monitor is not connected."))
            return
        self.chat_input.clear()

    def _on_monitor_users_changed(self, monitor_id):
        self.refresh_ttcom_users()

    def _on_monitor_status_changed(self, monitor_id):
        if self._view_mode == "dms" or self._active_conversation is not None:
            self.refresh_ttcom_users()

    def _on_ttcom_dm_changed(self, data):
        self.refresh_ttcom_users()
        contact = self._active_conversation
        if not contact or not isinstance(data, dict):
            return
        same = bool(data.get("connection_id")) and self._contact_key(data) == self._contact_key(contact)
        if same:
            self._load_chat_messages()

    def _announce(self, message):
        try:
            from .accessibility import announce
            announce(message)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def _refresh_icons(self):
        self._update_rail_styles()

    def _show_add_server(self):
        dlg = AddServerDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_data:
            from store import ServerEntry
            entry = ServerEntry(
                name=dlg.result_data["name"],
                host=dlg.result_data["host"],
                tcp_port=dlg.result_data["tcp_port"],
                udp_port=dlg.result_data["udp_port"],
                username=dlg.result_data["username"],
                password=dlg.result_data["password"],
                channel=dlg.result_data["channel"],
                encrypted=dlg.result_data["encrypted"],
            )
            self.main_window.server_store.add(entry)
            try:
                ensure_monitor_for_server(
                    getattr(self.main_window, "monitor_store", None), entry)
            except Exception:
                pass
            self.refresh_servers()

    def _show_import_tt(self):
        dlg = ImportTTDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.selected_path:
            return
        before = {s.id for s in self.main_window.server_store.servers}
        added, notes = self.main_window.server_store.import_tt_file(dlg.selected_path)
        if added:
            for entry in self.main_window.server_store.servers:
                if entry.id in before:
                    continue
                try:
                    ensure_monitor_for_server(
                        getattr(self.main_window, "monitor_store", None), entry)
                except Exception:
                    pass
            self.refresh_servers()
            msg = f"{added} server(s) imported from the .tt file."
            if notes:
                msg += "\n\n" + "\n".join(notes)
            QMessageBox.information(self, tr(self.main_window.settings_store, "Import Successful"), msg)
        else:
            msg = "\n".join(notes) if notes else "Nothing was imported."
            QMessageBox.warning(self, tr(self.main_window.settings_store, "Nothing Imported"), msg)

    def _connect_selected(self, item):
        idx = self.server_list.row(item)
        servers = self.main_window.server_store.servers
        if 0 <= idx < len(servers):
            self._connect_to(servers[idx])

    def _connect_to(self, server_entry):
        self.main_window.connect_to_server(server_entry)

    def _edit_server(self, entry):
        dialog = AddServerDialog(self, entry)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_data:
            return
        from store import ServerEntry
        edited = ServerEntry(server_id=entry.id, last_connected=entry.last_connected, **dialog.result_data)
        self.main_window.server_store.update(edited)
        ensure_monitor_for_server(getattr(self.main_window, "monitor_store", None), edited)
        self.refresh_servers()
        for index, server in enumerate(self.main_window.server_store.servers):
            if server.id == edited.id:
                self.server_list.setCurrentRow(index)
                break
        self.server_list.setFocus()

    def _remove_server(self, server_id):
        self.main_window.server_store.remove(server_id)
        self.refresh_servers()

    def showEvent(self, event):
        super().showEvent(event)
        display_name = self.main_window.settings_store.get("display_name", "User")
        self._update_topbar_avatar(display_name)
        self.topbar_name.setText(display_name)
        self.refresh_servers()
        self.refresh_ttcom_users()

    def _update_topbar_avatar(self, display_name):
        initial = display_name[0].upper() if display_name else "?"
        self.topbar_avatar.clear()
        self.topbar_avatar.setText(initial)
        self.topbar_avatar.setFixedSize(28, 28)
        self.topbar_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.topbar_avatar.setStyleSheet(f"""
            QLabel {{
                background: {ACCENT}; color: #000; font-size: 12px; font-weight: bold;
                border-radius: 14px;
            }}
        """)
        self.topbar_name.setStyleSheet(f"color: {TEXT}; font-size: 12px; font-weight: 500;")

    def refresh_servers(self):
        self._refresh_server_list()
        self._refresh_icons()

    def _open_new_window(self):
        if not self.main_window.launch_new_instance():
            QMessageBox.warning(self, tr(self.main_window.settings_store, "New Window"), "Could not open another ColliderTalk window.")

    def _show_voice_effects(self):
        self.main_window.show_voice_effects_dialog()

    def eventFilter(self, obj, event):
        if event.type() == event.Type.KeyPress and obj is self.server_list and event.key() == Qt.Key.Key_F2:
            row = obj.currentRow()
            servers = self.main_window.server_store.servers
            if 0 <= row < len(servers) and not event.isAutoRepeat():
                self._edit_server(servers[row])
            return True
        if event.type() == event.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if hasattr(obj, "click"):
                obj.click()
                return True
        return super().eventFilter(obj, event)
