"""Channel sidebar: the channel tree, with the people in each channel.

This tree shows everyone on the server, grouped by channel. It is a standard
tree control, so screen readers read it natively. Refreshes update the
existing rows in place whenever the shape of the tree is unchanged (for
example when someone starts or stops talking), so the keyboard position
never jumps and nothing is re-announced.
"""

import os

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QFrame, QTreeWidget, QTreeWidgetItem,
    QHeaderView, QMenu, QMessageBox, QInputDialog, QLineEdit
)
from PySide6.QtCore import Qt, QPointF, QRectF, QTimer
from PySide6.QtGui import (
    QColor, QPainter, QPolygonF, QContextMenuEvent, QIcon, QPixmap,
    QPainterPath, QAccessible, QAccessibleEvent, QAccessibleTableModelChangeEvent
)

from .style import BG_SECONDARY, BG_TERTIARY, ACCENT, TEXT, TEXT_DIM, BORDER
from .accessibility import announce, AccessibleMenu
from .i18n import tr
from .user_actions import UserActions

_PASSWORD_ROLE = Qt.ItemDataRole.UserRole + 1
_USER_ID_ROLE = Qt.ItemDataRole.UserRole + 2
_ITEM_KIND_ROLE = Qt.ItemDataRole.UserRole + 3
_USER_NAME_ROLE = Qt.ItemDataRole.UserRole + 4
_CURRENT_ROLE = Qt.ItemDataRole.UserRole + 5
_CONNECTION_ROLE = Qt.ItemDataRole.UserRole + 6
_AVATAR_ROLE = Qt.ItemDataRole.UserRole + 7

_AVATAR_ICON_CACHE = {}
_AVATAR_COLORS = (
    "#5865f2", "#3ba55d", "#faa81a", "#ed4245",
    "#eb459e", "#00b0f4", "#9b59b6", "#1abc9c",
)


def _avatar_icon(profile_path, name):
    """Small circular avatar icon for the member list, Discord style."""
    path = profile_path if profile_path and os.path.exists(profile_path) else ""
    try:
        mtime = os.path.getmtime(path) if path else 0
    except OSError:
        mtime = 0
    key = (path, mtime, (name or "?").strip().lower())
    cached = _AVATAR_ICON_CACHE.get(key)
    if cached is not None:
        return cached

    size = 20
    scale = 2
    px_size = size * scale
    pix = QPixmap(px_size, px_size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    rect = QRectF(0, 0, px_size, px_size)
    loaded = False
    if path:
        source = QPixmap(path)
        if not source.isNull():
            source = source.scaled(
                px_size, px_size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation)
            clip = QPainterPath()
            clip.addEllipse(rect)
            painter.save()
            painter.setClipPath(clip)
            dx = (source.width() - px_size) // 2
            dy = (source.height() - px_size) // 2
            painter.drawPixmap(-dx, -dy, source)
            painter.restore()
            loaded = True
    if not loaded:
        initial = (name or "?").strip()[:1].upper() or "?"
        color_index = sum(ord(ch) for ch in (name or "?")) % len(_AVATAR_COLORS)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_AVATAR_COLORS[color_index]))
        painter.drawEllipse(rect)
        painter.setPen(QColor("#ffffff"))
        font = painter.font()
        font.setPixelSize(int(px_size * 0.52))
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, initial)
    painter.end()
    pix.setDevicePixelRatio(scale)
    icon = QIcon(pix)
    _AVATAR_ICON_CACHE[key] = icon
    return icon


class _ChannelTree(QTreeWidget):
    """QTreeWidget with custom triangle branch arrows."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._accessibility_reset_needed = False
        self._accessibility_timer = QTimer(self)
        self._accessibility_timer.setSingleShot(True)
        self._accessibility_timer.timeout.connect(self._refresh_accessibility)
        self.itemCollapsed.connect(self._on_collapsed)
        self.itemExpanded.connect(self._queue_accessibility_refresh)

    def _queue_accessibility_refresh(self, _item):
        self._accessibility_timer.start(0)

    def _on_collapsed(self, item):
        # Qt 6.12's QAccessibleTree caches children by visible row. Collapse
        # removes rows without resetting that cache, leaving stale child IDs.
        self._accessibility_reset_needed = True
        self._queue_accessibility_refresh(item)

    def _refresh_accessibility(self):
        reset = self._accessibility_reset_needed
        self._accessibility_reset_needed = False
        active = QAccessible.isActive()
        if active and reset:
            event = QAccessibleTableModelChangeEvent(
                self, QAccessibleTableModelChangeEvent.ModelChangeType.ModelReset)
            QAccessible.updateAccessibility(event)

        current = self.currentItem()
        visible = current
        ancestor = current.parent() if current else None
        while ancestor is not None:
            if not ancestor.isExpanded():
                visible = ancestor
            ancestor = ancestor.parent()
        if visible is not current:
            self.setCurrentItem(visible)
            self.scrollToItem(visible)
        elif active and self.hasFocus() and current is not None:
            # Expansion resets Qt's child IDs as well. Report the newly resolved
            # focused row so assistive technology leaves the stale provider.
            interface = QAccessible.queryAccessibleInterface(self)
            focused = interface.focusChild() if interface else None
            if focused and focused.isValid() and not focused.state().invisible:
                QAccessible.updateAccessibility(QAccessibleEvent(focused, QAccessible.Event.Focus))

    def drawBranches(self, painter, rect, index):
        model = self.model()
        if not model.hasChildren(index):
            return
        # Root channels always stay open, so they do not get a close arrow.
        if not index.parent().isValid():
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(TEXT_DIM))
        painter.setPen(Qt.PenStyle.NoPen)

        mid_y = rect.center().y()
        x = rect.left() + 4
        s = 4

        is_open = self.isExpanded(index)
        if is_open:
            path = QPolygonF([
                QPointF(x, mid_y - s),
                QPointF(x + s * 2, mid_y - s),
                QPointF(x + s, mid_y + s - 1),
            ])
        else:
            path = QPolygonF([
                QPointF(x, mid_y - s),
                QPointF(x + s, mid_y),
                QPointF(x, mid_y + s),
            ])
        painter.drawPolygon(path)
        painter.restore()

    def mousePressEvent(self, event):
        index = self.indexAt(event.pos())
        if index.isValid():
            rect = self.visualRect(index)
            branch_width = self.indentation()
            click_x = event.pos().x() - rect.left()
            if click_x < branch_width and self.model().hasChildren(index):
                if not index.parent().isValid():
                    # Root channels are always open and cannot be closed.
                    event.accept()
                    return
                self.setExpanded(index, not self.isExpanded(index))
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        modifiers = event.modifiers()
        item = self.currentItem()
        # Keyboard context menu: Menu key or Shift+F10.
        if key == Qt.Key.Key_Menu or (
                key == Qt.Key.Key_F10 and modifiers & Qt.KeyboardModifier.ShiftModifier):
            if item is not None:
                rect = self.visualItemRect(item)
                self.customContextMenuRequested.emit(rect.center())
                event.accept()
                return
        # Root channels are always open and cannot be closed with Left.
        if key == Qt.Key.Key_Left and item is not None:
            if (item.data(0, _ITEM_KIND_ROLE) == "channel"
                    and item.parent() is None):
                event.accept()
                return
        # Enter / Space on a person opens a DM; on a channel it joins.
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and item is not None:
            self.itemActivated.emit(item, 0)
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        # Keyboard (Menu key / Shift+F10): open the menu on the current item.
        if event.reason() == QContextMenuEvent.Reason.Keyboard:
            item = self.currentItem()
            if item:
                rect = self.visualItemRect(item)
                self.customContextMenuRequested.emit(rect.center())
                event.accept()
                return
        super().contextMenuEvent(event)


class ChannelSidebar(QWidget):
    def __init__(self, server_page):
        super().__init__()
        self.server_page = server_page
        self.setFixedWidth(240)
        self.setStyleSheet(f"background: {BG_SECONDARY}; border-right: 1px solid {BORDER};")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Header
        from PySide6.QtWidgets import QHBoxLayout, QPushButton
        header = QFrame()
        header.setFixedHeight(48)
        header.setStyleSheet(f"border-bottom: 1px solid {BORDER};")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(12, 0, 4, 0)
        header_label = QLabel(tr(self.server_page.main_window.settings_store, "Channels"))
        header_label.setStyleSheet(f"font-weight: bold; font-size: 13px; color: {TEXT};")
        header_layout.addWidget(header_label)
        header_layout.addStretch()

        self.create_btn = QPushButton("+")
        self.create_btn.setFixedSize(28, 28)
        self.create_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Create Channel"))
        self.create_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Create a new channel"))
        self.create_btn.setStyleSheet(f"""
            QPushButton {{ background: {BG_TERTIARY}; color: {TEXT}; font-size: 16px; font-weight: bold; border-radius: 6px; }}
            QPushButton:hover {{ background: {ACCENT}; color: #000; }}
        """)
        self.create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.create_btn.setToolTip(tr(self.server_page.main_window.settings_store, "Create Channel"))
        self.create_btn.clicked.connect(self._create_channel_dialog)
        self.create_btn.setVisible(False)
        header_layout.addWidget(self.create_btn)
        layout.addWidget(header)

        # Channel tree
        self.tree = _ChannelTree()
        self.tree.setHeaderHidden(True)
        self.tree.setAnimated(False)
        self.tree.setIndentation(20)
        self.tree.setRootIsDecorated(True)
        self.tree.setExpandsOnDoubleClick(True)
        self.tree.setItemsExpandable(True)
        self.tree.setAccessibleName(tr(self.server_page.main_window.settings_store, "Channels and people"))
        self.tree.setAccessibleDescription(tr(
            self.server_page.main_window.settings_store,
            "Channel list. Use Up and Down arrow keys to move. Press Right to open a subchannel and Left to close it. Press Enter on a channel to join it, or on a person to open a direct message. Press the Menu key or Shift+F10 to open options for the selected channel or person."))
        self.setFocusProxy(self.tree)
        self.tree.setStyleSheet(f"""
            QTreeWidget {{
                background: transparent; border: none; outline: none;
                color: {TEXT_DIM};
            }}
            QTreeWidget::item {{
                padding: 6px 8px; border-radius: 4px; margin: 1px 4px;
                min-height: 28px;
            }}
            QTreeWidget::item:hover {{ background: {BG_TERTIARY}; color: {TEXT}; }}
            QTreeWidget::item:selected {{ background: {BG_TERTIARY}; color: {TEXT}; }}
            QTreeWidget:focus {{ border: 1px solid {ACCENT}; }}
            QTreeWidget::branch {{ image: none; border-image: none; }}
        """)
        self.tree.itemClicked.connect(self._on_click)
        self.tree.itemActivated.connect(self._on_click)
        self.tree.itemDoubleClicked.connect(self._on_click)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_context_menu)
        layout.addWidget(self.tree, 1)

    def _collect_expanded_ids(self):
        expanded = set()

        def walk(item):
            if (item.data(0, _ITEM_KIND_ROLE) == "channel"
                    and self.tree.isExpanded(self.tree.indexFromItem(item))):
                cid = item.data(0, Qt.ItemDataRole.UserRole)
                if cid:
                    expanded.add(cid)
            for i in range(item.childCount()):
                walk(item.child(i))

        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))
        return expanded

    def _restore_expanded_ids(self, expanded):
        # Root channels always stay open.  Subchannels keep the state the
        # user chose for them.
        def walk(item):
            kind = item.data(0, _ITEM_KIND_ROLE)
            cid = item.data(0, Qt.ItemDataRole.UserRole)
            if kind == "channel" and cid in expanded:
                self.tree.setExpanded(self.tree.indexFromItem(item), True)
            for i in range(item.childCount()):
                walk(item.child(i))

        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            self.tree.setExpanded(self.tree.indexFromItem(top), True)
            for j in range(top.childCount()):
                child = top.child(j)
                if child.data(0, _ITEM_KIND_ROLE) == "channel":
                    walk(child)

    def _item_key(self, item):
        if item is None:
            return None
        if item.data(0, _ITEM_KIND_ROLE) == "user":
            return ("user", int(item.data(0, _USER_ID_ROLE) or 0), item.data(0, _CONNECTION_ROLE))
        return ("channel", item.data(0, Qt.ItemDataRole.UserRole))

    def _iter_items(self):
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount() - 1, -1, -1)]
        while stack:
            item = stack.pop()
            yield item
            for i in range(item.childCount() - 1, -1, -1):
                stack.append(item.child(i))

    def _find_item_by_key(self, key):
        if key is None:
            return None
        for item in self._iter_items():
            if self._item_key(item) == key:
                return item
        return None

    @staticmethod
    def _sorted_members(users_by_channel, ch_id):
        members = list((users_by_channel or {}).get(ch_id, []) or [])
        members.sort(key=lambda u: (
            (u.get("nickname") or u.get("username") or "").strip().lower(),
            int(u.get("user_id", 0) or 0)))
        return members

    def _tree_shape(self, channels, users_by_channel):
        """Everything that decides which rows exist and in what order."""
        shape = []

        def walk(ch):
            cid = ch.get("channel_id", 0)
            shape.append(("c", cid, ch.get("parent_id", 0)))
            for u in self._sorted_members(users_by_channel, cid):
                shape.append(("u", int(u.get("user_id", 0) or 0), u.get("connection_id")))
            kids = sorted((c for c in channels if c.get("parent_id", 0) == cid),
                          key=lambda c: c.get("name", ""))
            for kid in kids:
                walk(kid)

        for root in sorted((c for c in channels if c.get("parent_id", 0) == 0),
                           key=lambda c: c.get("name", "")):
            walk(root)
        return tuple(shape)

    def refresh(self):
        current_id = self.server_page.current_channel_id
        can_create = self.server_page.is_admin
        if getattr(self.server_page.main_window, "independent", False):
            can_create = "create" in self.server_page.moderation_actions()
        self.create_btn.setVisible(can_create)

        client = self.server_page.main_window.client
        try:
            channels = client.channels() if client else []
        except Exception:
            channels = []

        if not channels:
            self.tree.clear()
            self._last_shape = None
            return

        # Group logged-in users by channel for the member list
        users_by_channel = {}
        try:
            server_users = client.server_users()
        except Exception:
            server_users = []
        for u in server_users:
            try:
                cid = int(u.get("channel_id", 0) or 0)
            except (TypeError, ValueError):
                cid = 0
            if cid:
                users_by_channel.setdefault(cid, []).append(u)

        channels_by_id = {c.get("channel_id", 0): c for c in channels}
        users_by_id = {int(u.get("user_id", 0) or 0): u for u in server_users}
        if users_by_id:
            try:
                # People who left the server can no longer be moved.
                self.server_page.prune_selected_for_move(set(users_by_id))
            except Exception:
                pass
        shape = self._tree_shape(channels, users_by_channel)

        if shape == getattr(self, "_last_shape", None) and self.tree.topLevelItemCount():
            # Same rows as before: just update their text in place.
            for item in self._iter_items():
                if item.data(0, _ITEM_KIND_ROLE) == "user":
                    user = users_by_id.get(int(item.data(0, _USER_ID_ROLE) or 0))
                    if user is not None:
                        self._fill_user_item(item, user)
                else:
                    ch = channels_by_id.get(item.data(0, Qt.ItemDataRole.UserRole))
                    if ch is not None:
                        self._fill_channel_item(item, ch)
            return

        # The rows changed (people moved, channels added...): rebuild, then
        # put the cursor back on the same channel or person.
        previous_key = self._item_key(self.tree.currentItem())
        had_focus = self.tree.hasFocus()
        expanded_ids = self._collect_expanded_ids()
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        roots = sorted((c for c in channels if c.get("parent_id", 0) == 0),
                       key=lambda c: c.get("name", ""))
        for ch in roots:
            self._add_channel(ch, channels, None, users_by_channel)
        self._restore_expanded_ids(expanded_ids)
        self._last_shape = shape

        target = self._find_item_by_key(previous_key)
        if target is not None:
            parent = target.parent()
            while parent is not None:
                self.tree.setExpanded(self.tree.indexFromItem(parent), True)
                parent = parent.parent()
            self.tree.setCurrentItem(target)
            self.tree.scrollToItem(target)
        elif current_id:
            self._scroll_to_channel(current_id)
        self.tree.setUpdatesEnabled(True)
        if had_focus and not self.tree.hasFocus():
            self.tree.setFocus(Qt.FocusReason.OtherFocusReason)

    def focus_tree(self):
        """Open the people list for the selected channel and focus it."""
        target = self.tree.currentItem()
        if target is None:
            current_id = self.server_page.current_channel_id
            if current_id:
                for i in range(self.tree.topLevelItemCount()):
                    found = self._find_item_by_channel(self.tree.topLevelItem(i), current_id)
                    if found is not None:
                        target = found
                        break
        if target is None and self.tree.topLevelItemCount():
            target = self.tree.topLevelItem(0)

        if target is not None:
            # Open every channel above the target and the target itself, so
            # the people under the whitened/selected channel are shown.
            ancestor = target.parent()
            while ancestor is not None:
                self.tree.setExpanded(self.tree.indexFromItem(ancestor), True)
                ancestor = ancestor.parent()
            if (target.data(0, _ITEM_KIND_ROLE) == "channel"
                    and target.childCount() > 0):
                self.tree.setExpanded(self.tree.indexFromItem(target), True)
            self.tree.setCurrentItem(target)
            self.tree.scrollToItem(target)

        try:
            window = self.window()
            if window is not None and not window.isActiveWindow():
                window.raise_()
                window.activateWindow()
        except Exception:
            pass
        self.tree.setFocus(Qt.FocusReason.ShortcutFocusReason)
        try:
            s = self.server_page.main_window.settings_store
            if target is None:
                announce(tr(s, "Channel list"))
                return
            item_text = target.data(0, Qt.ItemDataRole.AccessibleTextRole) or target.text(0)
            if target.data(0, _ITEM_KIND_ROLE) == "channel":
                names = []
                for i in range(target.childCount()):
                    child = target.child(i)
                    if child.data(0, _ITEM_KIND_ROLE) == "user":
                        names.append(child.data(0, _USER_NAME_ROLE) or child.text(0))
                if names:
                    announce(tr(s, "Channel list. {item}. People: {names}",
                                item=item_text, names=", ".join(names)))
                else:
                    announce(tr(s, "Channel list. {item}. No one is in this channel.",
                                item=item_text))
            else:
                announce(tr(s, "Channel list. {item}", item=item_text))
        except Exception:
            pass

    def _find_item_by_channel(self, item, ch_id):
        if (item.data(0, _ITEM_KIND_ROLE) == "channel"
                and item.data(0, Qt.ItemDataRole.UserRole) == ch_id):
            return item
        for i in range(item.childCount()):
            found = self._find_item_by_channel(item.child(i), ch_id)
            if found is not None:
                return found
        return None

    @staticmethod
    def _set_if_changed(item, role, value):
        if item.data(0, role) != value:
            item.setData(0, role, value)

    def _fill_channel_item(self, item, ch):
        s = self.server_page.main_window.settings_store
        ch_id = ch.get("channel_id", 0)
        name = ch.get("name", "Unknown")
        user_count = ch.get("user_count", 0)
        has_password = ch.get("has_password", False)
        is_voice = "voice" in name.lower() or ch.get("max_users", 0) > 0

        if is_voice and has_password:
            icon = "\U0001F50A\U0001F512 "
        elif is_voice:
            icon = "\U0001F50A "
        elif has_password:
            icon = "# \U0001F512 "
        else:
            icon = "#  "
        if item.text(0) != f"{icon}{name}  ({user_count})":
            item.setText(0, f"{icon}{name}  ({user_count})")
        self._set_if_changed(item, _PASSWORD_ROLE, has_password)

        acc_text = f"Channel {name}"
        if ch_id == self.server_page.current_channel_id:
            acc_text += ", " + tr(s, "your channel")
        if has_password:
            acc_text += ", password protected"
        if user_count == 1:
            acc_text += ", 1 user"
        elif user_count > 1:
            acc_text += f", {user_count} users"
        self._set_if_changed(item, Qt.ItemDataRole.AccessibleTextRole, acc_text)
        self._set_if_changed(item, Qt.ItemDataRole.AccessibleDescriptionRole,
                             tr(s, "Press Menu key or Shift+F10 for channel options"))

        is_current = ch_id == self.server_page.current_channel_id
        if bool(item.data(0, _CURRENT_ROLE)) != is_current:
            item.setData(0, _CURRENT_ROLE, is_current)
            font = item.font(0)
            font.setBold(is_current)
            item.setFont(0, font)
            if is_current:
                item.setForeground(0, QColor(ACCENT))
                item.setBackground(0, QColor("#00d4aa15"))
            else:
                item.setData(0, Qt.ItemDataRole.ForegroundRole, None)
                item.setData(0, Qt.ItemDataRole.BackgroundRole, None)

    def _fill_user_item(self, item, user):
        s = self.server_page.main_window.settings_store
        uid = int(user.get("user_id", 0) or 0)
        my_uid = int(getattr(self.server_page, "my_user_id", 0) or 0)
        is_me = bool(uid) and uid == my_uid
        raw_name = (user.get("nickname") or user.get("username") or "User").strip()
        name = raw_name + (tr(s, " (you)") if is_me else "")
        self._set_if_changed(item, _USER_NAME_ROLE, raw_name)
        self._set_if_changed(item, _CONNECTION_ROLE, user.get("connection_id"))
        if getattr(self.server_page.main_window, "independent", False):
            from backend import profile as profile_mod
            path = (s.get("profile_path") or profile_mod.get_profile_path()) if is_me else profile_mod.avatar_path_for_user(user, True)
            try:
                stamp = os.path.getmtime(path) if path else 0
            except OSError:
                stamp = 0
            avatar = (path or "", stamp, raw_name)
            if item.data(0, _AVATAR_ROLE) != list(avatar):
                item.setData(0, _AVATAR_ROLE, list(avatar))
                item.setIcon(0, _avatar_icon(path, raw_name))

        talking = bool(user.get("is_talking"))
        muted = bool(user.get("is_muted"))
        prefix = "\U0001F50A " if talking else ("\U0001F507 " if muted else "\u2022 ")
        if item.text(0) != prefix + name:
            item.setText(0, prefix + name)

        # Speaking is shown visually only. Putting it in the spoken name
        # would make the screen reader repeat the row every time someone
        # starts or stops talking.
        acc = tr(s, "User {name}", name=name)
        if user.get("connection_id"):
            acc += f", Client ID {uid}"
        if muted:
            acc += ", " + tr(s, "muted")
        if user.get("is_media_muted", False):
            acc += ", " + tr(s, "Media file muted")
        status_msg = (user.get("status_message") or "").strip()
        if status_msg:
            acc += ", " + status_msg
        try:
            if not is_me and self.server_page.is_selected_for_move(uid):
                acc += ", " + tr(s, "Selected for move")
        except Exception:
            pass
        self._set_if_changed(item, Qt.ItemDataRole.AccessibleTextRole, acc)
        hint = tr(s, "Press Menu key or Shift+F10 for options") if is_me else tr(
            s, "Press Enter to open a direct message, or the Menu key for more options")
        self._set_if_changed(item, Qt.ItemDataRole.AccessibleDescriptionRole, hint)
        if item.toolTip(0) != name:
            item.setToolTip(0, name)

    def _add_channel(self, ch, all_channels, parent_item, users_by_channel=None):
        item = QTreeWidgetItem()
        ch_id = ch.get("channel_id", 0)
        item.setData(0, Qt.ItemDataRole.UserRole, ch_id)
        item.setData(0, _ITEM_KIND_ROLE, "channel")
        self._fill_channel_item(item, ch)

        if parent_item:
            parent_item.addChild(item)
        else:
            self.tree.addTopLevelItem(item)

        # People in this channel come first, then its subchannels.
        my_uid = int(getattr(self.server_page, "my_user_id", 0) or 0)
        for user in self._sorted_members(users_by_channel, ch_id):
            user_item = QTreeWidgetItem()
            uid = int(user.get("user_id", 0) or 0)
            user_item.setData(0, _USER_ID_ROLE, uid)
            user_item.setData(0, _ITEM_KIND_ROLE, "user")
            user_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            raw_name = (user.get("nickname") or user.get("username") or "User").strip()
            profile_path = None
            try:
                from backend import profile as profile_mod
            except Exception:
                try:
                    import profile as profile_mod
                except Exception:
                    profile_mod = None
            if profile_mod is not None:
                try:
                    if uid and uid == my_uid:
                        profile_path = self.server_page.main_window.settings_store.get("profile_path")
                        if not profile_path:
                            profile_path = profile_mod.get_profile_path()
                    else:
                        profile_path = profile_mod.avatar_path_for_user(user, getattr(self.server_page.main_window, "independent", False))
                except Exception:
                    profile_path = None
            user_item.setIcon(0, _avatar_icon(profile_path, raw_name))
            user_item.setForeground(0, QColor(ACCENT if uid and uid == my_uid else TEXT_DIM))
            self._fill_user_item(user_item, user)
            item.addChild(user_item)

        children = [c for c in all_channels if c.get("parent_id", 0) == ch_id]
        children.sort(key=lambda c: c.get("name", ""))
        for child_ch in children:
            self._add_channel(child_ch, all_channels, item, users_by_channel)

    def _scroll_to_channel(self, ch_id):
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if self._find_and_scroll(item, ch_id):
                return

    def _find_and_scroll(self, item, ch_id):
        if item.data(0, Qt.ItemDataRole.UserRole) == ch_id:
            self.tree.scrollToItem(item)
            self.tree.setCurrentItem(item)
            return True
        for i in range(item.childCount()):
            if self._find_and_scroll(item.child(i), ch_id):
                return True
        return False

    def open_selected_dm(self):
        """Open a direct message with the person selected in the tree."""
        item = self.tree.currentItem()
        if item is not None and item.data(0, _ITEM_KIND_ROLE) == "user":
            self._open_user_dm(item)
            return
        announce(tr(self.server_page.main_window.settings_store,
                    "Select a person in the channel list first."))

    def _open_user_dm(self, item):
        uid = int(item.data(0, _USER_ID_ROLE) or 0)
        if not uid or uid == int(getattr(self.server_page, "my_user_id", 0) or 0):
            return
        if getattr(self.server_page.main_window, "independent", False):
            user = self.server_page.main_window.client.get_user(uid) or {}
            if not user.get("connection_id") or user["connection_id"] != item.data(0, _CONNECTION_ROLE):
                announce("Participant left. Refreshing the list.")
                self.refresh()
                return
        name = item.data(0, _USER_NAME_ROLE) or ""
        self.server_page.open_dm(uid, name or None)

    def _on_click(self, item, col):
        if item.data(0, _ITEM_KIND_ROLE) == "user":
            self._open_user_dm(item)
            return
        ch_id = item.data(0, Qt.ItemDataRole.UserRole)
        if not ch_id:
            return
        self._join(ch_id, item.data(0, _PASSWORD_ROLE))

    def _on_context_menu(self, pos):
        item = self.tree.itemAt(pos)
        if not item:
            return
        s = self.server_page.main_window.settings_store
        if item.data(0, _ITEM_KIND_ROLE) == "user":
            uid = int(item.data(0, _USER_ID_ROLE) or 0)
            if not uid:
                return
            user = None
            try:
                user = self.server_page.main_window.client.get_user(uid)
            except Exception:
                user = None
            if getattr(self.server_page.main_window, "independent", False) and (
                    not user or not user.get("connection_id") or user["connection_id"] != item.data(0, _CONNECTION_ROLE)):
                announce("Participant left. Refreshing the list.")
                self.refresh()
                return
            if not user:
                user = {"user_id": uid, "nickname": item.data(0, _USER_NAME_ROLE) or ""}
            actions = UserActions(self.server_page, user, self, on_change=self.refresh)
            actions.exec_menu(self.tree.mapToGlobal(pos))
            return
        ch_id = item.data(0, Qt.ItemDataRole.UserRole)
        if not ch_id:
            return

        can_move = True
        if getattr(self.server_page.main_window, "independent", False):
            actions = self.server_page.moderation_actions(ch_id)
            can_create, can_modify = "create" in actions, "modify" in actions
            can_move, can_ban = "move" in actions, "room_ban" in actions
        else:
            can_create = can_modify = self._can_modify_channel(ch_id)
            can_ban = self._can_ban_in_channel(ch_id)

        menu = AccessibleMenu(self)

        join_action = menu.addAction(tr(s, "Join Channel"))
        join_action.triggered.connect(lambda: self._join(ch_id, item.data(0, _PASSWORD_ROLE)))

        independent = getattr(self.server_page.main_window, "independent", False)
        new_action = menu.addAction("Create and Join Temporary Channel" if independent else tr(s, "New Channel"))
        new_action.setEnabled(can_create)
        if can_create:
            new_action.triggered.connect(lambda: self._create_subchannel(ch_id))

        if independent and "modify" in self.server_page.moderation_actions():
            permanent = menu.addAction("Create Permanent Channel")
            permanent.triggered.connect(lambda: self._create_subchannel(ch_id, permanent=True))

        props_action = menu.addAction(tr(s, "Channel Properties"))
        props_action.setEnabled(can_modify)
        if can_modify:
            props_action.triggered.connect(lambda: self._show_channel_properties(ch_id))

        delete_action = menu.addAction(tr(s, "Delete Channel"))
        can_delete = can_modify
        if independent:
            can_delete = ("modify" in self.server_page.moderation_actions() and
                          bool(self.server_page.main_window.client.channel_details(ch_id).get("parent_id")))
        delete_action.setEnabled(can_delete)
        if can_delete:
            delete_action.triggered.connect(lambda: self._delete_channel(ch_id))

        selected = list(getattr(self.server_page, "selected_for_move", []) or [])
        move_action = menu.addAction(tr(s, "Move Here"))
        move_action.setEnabled(can_move and bool(selected))
        move_action.triggered.connect(lambda: self._move_selected_here(ch_id))

        bans_action = menu.addAction(tr(s, "Channel Banned Users"))
        bans_action.setEnabled(can_ban)
        if can_ban:
            bans_action.triggered.connect(lambda: self._show_channel_bans(ch_id))

        share_action = menu.addAction(tr(s, "Share Channel"))
        share_action.triggered.connect(lambda: self._share_channel(ch_id))

        menu.exec(self.tree.mapToGlobal(pos))

    def _can_modify_channel(self, ch_id):
        sp = self.server_page
        if getattr(sp, "is_admin", False):
            return True
        client = sp.main_window.client
        try:
            acc = client.my_account_info() or {}
            rights = int(acc.get("user_rights", 0) or 0)
            if int(acc.get("user_type", 0) or 0) == 2:
                return True
            # USERRIGHT_CREATE_TEMPORARY_CHANNEL=0x4, USERRIGHT_MODIFY_CHANNELS=0x8
            if rights & (0x00000004 | 0x00000008):
                return True
            if ch_id and client.is_channel_operator(ch_id):
                return True
        except Exception:
            pass
        return False

    def _can_ban_in_channel(self, ch_id):
        if self._can_modify_channel(ch_id):
            return True
        sp = self.server_page
        client = sp.main_window.client
        try:
            acc = client.my_account_info() or {}
            rights = int(acc.get("user_rights", 0) or 0)
            # USERRIGHT_KICK_USERS=0x20, USERRIGHT_BAN_USERS=0x40
            if rights & (0x00000020 | 0x00000040):
                return True
        except Exception:
            pass
        return False

    def _show_channel_properties(self, ch_id):
        from .channel_dialogs import ChannelPropertiesDialog
        dlg = ChannelPropertiesDialog(self, self.server_page, ch_id)
        if dlg.exec():
            self.refresh()

    def _show_channel_bans(self, ch_id):
        from .channel_dialogs import ChannelBannedUsersDialog
        dlg = ChannelBannedUsersDialog(self, self.server_page, ch_id)
        dlg.exec()

    def _share_channel(self, ch_id):
        from .channel_dialogs import ShareChannelDialog
        dlg = ShareChannelDialog(self, self.server_page, ch_id)
        dlg.exec()

    def _delete_channel(self, ch_id):
        s = self.server_page.main_window.settings_store
        name = ""
        try:
            for c in self.server_page.main_window.client.channels():
                if c.get("channel_id") == ch_id:
                    name = c.get("name", "")
                    break
        except Exception:
            pass
        confirm_text = (tr(s, "Delete channel \"{name}\"?", name=name) if name
                        else tr(s, "Delete this channel?"))
        reply = QMessageBox.question(
            self, tr(s, "Delete Channel"), confirm_text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            self.server_page.main_window.client.doRemoveChannel(int(ch_id))
            if getattr(self.server_page.main_window, "independent", False):
                return
            msg = tr(s, "Channel deleted.")
        except Exception as e:
            msg = tr(s, "Could not delete channel.") + f" ({e})"
        self.server_page.chat_panel.on_system_message(msg, bold=True)
        announce(msg)
        self.refresh()

    def _join(self, ch_id, has_password=False):
        client = self.server_page.main_window.client
        password = ""
        if has_password and not (getattr(self.server_page.main_window, "independent", False) and
                                 client.channel_details(ch_id).get("can_join_directly")):
            # Admins receive private channel passwords from the server, so
            # join directly without asking for the password again.
            try:
                if not getattr(self.server_page.main_window, "independent", False):
                    password = client.admin_channel_password(ch_id) or ""
            except Exception:
                password = ""
            if not password:
                password, ok = QInputDialog.getText(
                    self, tr(self.server_page.main_window.settings_store, "Channel Password"),
                    tr(self.server_page.main_window.settings_store, "Enter password for this channel:"),
                    QLineEdit.Password
                )
                if not ok:
                    return
        client.join_channel(ch_id, password)

    def _move_selected_here(self, ch_id):
        s = self.server_page.main_window.settings_store
        count = self.server_page.move_selected_users_to(ch_id)
        if getattr(self.server_page.main_window, "independent", False):
            return
        msg = tr(s, "Moved {count} user(s).", count=count)
        self.server_page.chat_panel.on_system_message(msg, bold=True)
        announce(msg)

    def _show_channel_join(self, ch_id):
        chans = self.server_page.main_window.client.channels()
        ch_name = ""
        ch_topic = ""
        for c in chans:
            if c.get("channel_id") == ch_id:
                ch_name = c.get("name", "")
                ch_topic = c.get("topic", "")
                break
        self.server_page.chat_panel.on_system_message(tr(self.server_page.main_window.settings_store, "Joined Channel /{name}/", name=ch_name), bold=True)
        if ch_topic:
            self.server_page.chat_panel.on_system_message(tr(self.server_page.main_window.settings_store, "Topic: {topic}", topic=ch_topic))
        if ch_name:
            announce(tr(self.server_page.main_window.settings_store, "Joined channel {name}", name=ch_name))
        self.refresh()

    def _create_subchannel(self, parent_id, permanent=False):
        s = self.server_page.main_window.settings_store
        parent_name = ""
        try:
            for c in self.server_page.main_window.client.channels():
                if int(c.get("channel_id", 0)) == int(parent_id):
                    parent_name = c.get("name", "") or ""
                    break
        except Exception:
            pass
        prompt = tr(s, "Channel name:")
        if parent_name:
            prompt = tr(s, "New channel under {name}. Channel name:", name=parent_name)
        name, ok = QInputDialog.getText(
            self, tr(s, "New Channel"), prompt)
        if ok and name.strip():
            client = self.server_page.main_window.client
            try:
                options = {"permanent": True} if permanent else {}
                result = client.create_channel(name.strip(), parent_id=int(parent_id), **options)
                if not result:
                    QMessageBox.warning(self, tr(s, "New Channel"),
                                        tr(s, "Could not create the channel."))
                elif not getattr(self.server_page.main_window, "independent", False):
                    msg = tr(s, "Channel created.")
                    self.server_page.chat_panel.on_system_message(msg, bold=True)
                    announce(msg)
            except Exception as e:
                QMessageBox.warning(self, tr(s, "Error"), str(e))

    def _create_channel_dialog(self):
        from PySide6.QtWidgets import QComboBox
        store = self.server_page.main_window.settings_store
        client = self.server_page.main_window.client
        name, ok = QInputDialog.getText(self, tr(store, "Create Channel"), tr(store, "Channel name:"))
        if not ok or not name.strip() or not client or client is not self.server_page.main_window.client:
            return

        # Ask for parent channel
        try:
            channels = client.channels()
        except Exception:
            channels = []

        if getattr(self.server_page.main_window, "independent", False):
            channels = [c for c in channels if c.get("parent_id")]
        parent_names = [tr(self.server_page.main_window.settings_store, "(Root)")] + [c.get("name", "") for c in channels]
        parent_ids = [0] + [c.get("channel_id", 0) for c in channels]

        from PySide6.QtWidgets import QDialog, QVBoxLayout, QComboBox, QPushButton as QPushBtn
        parent_dlg = QDialog(self)
        parent_dlg.setWindowTitle(tr(self.server_page.main_window.settings_store, "Parent Channel"))
        parent_dlg.setMinimumWidth(350)
        parent_dlg.setStyleSheet(f"background: {BG_SECONDARY}; color: {TEXT};")
        pdl = QVBoxLayout(parent_dlg)
        pdl.setContentsMargins(16, 16, 16, 16)
        lbl = QLabel(tr(self.server_page.main_window.settings_store, "Create under:"))
        pdl.addWidget(lbl)
        combo = QComboBox()
        combo.setAccessibleName(tr(self.server_page.main_window.settings_store, "Parent Channel"))
        combo.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Select the parent channel to create under"))
        combo.addItems(parent_names)
        pdl.addWidget(combo)
        independent = getattr(self.server_page.main_window, "independent", False)
        permanent = None
        if independent:
            from .channel_codec import CodecPicker
            codec = CodecPicker()
            pdl.addWidget(codec)
        if independent and "modify" in self.server_page.moderation_actions():
            from PySide6.QtWidgets import QCheckBox
            permanent = QCheckBox("Permanent channel (stay in current room)")
            pdl.addWidget(permanent)
        ok_btn = QPushBtn("Create and Join" if independent else tr(store, "Create Channel"))
        if permanent is not None:
            permanent.toggled.connect(lambda checked: ok_btn.setText("Create" if checked else "Create and Join"))
        ok_btn.clicked.connect(parent_dlg.accept)
        pdl.addWidget(ok_btn)

        if parent_dlg.exec() != QDialog.DialogCode.Accepted:
            return

        parent_id = parent_ids[combo.currentIndex()]
        try:
            if client is not self.server_page.main_window.client:
                return
            options = {"permanent": True} if permanent and permanent.isChecked() else {}
            if independent:
                right = "modify" if options else "create"
                if right not in self.server_page.moderation_actions():
                    raise ValueError("Your channel permissions have changed. Reopen Create Channel.")
                options["audiocodec"] = codec.combo.currentData()
            client.create_channel(name.strip(), parent_id=parent_id, **options)
            self.refresh()
        except Exception as e:
            QMessageBox.warning(self, tr(self.server_page.main_window.settings_store, "Error"), str(e))
