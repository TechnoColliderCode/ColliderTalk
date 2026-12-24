"""Shared participant actions for the channel tree and voice grid."""

import math

from PySide6.QtCore import Qt

from .style import BG_SECONDARY, ACCENT, TEXT
from .accessibility import announce, AccessibleMenu
from .i18n import tr

from backend.teamtalk_values import (SOUND_VOLUME_MAX, SOUND_VOLUME_DEFAULT,
                                     SUBSCRIPTION_ITEMS)
from backend.volume_log import volume_debug_log
from backend.participant import same_participant, display_name


class UserActions:
    """Menu and actions for a single user.

    `user` is the user dict from the client; `parent` is the widget that
    owns dialogs and message boxes; `on_change` runs after anything that
    changes how the user should be shown (mute, move selection).
    """

    def __init__(self, server_page, user, parent, on_change=None):
        self.server_page = server_page
        self.independent = getattr(getattr(server_page, "main_window", None), "independent", False)
        self._session = server_page.main_window.client if self.independent else None
        self.user = dict(user or {})
        self.parent = parent
        self._on_change = on_change
        uid = int(self.user.get("user_id", 0) or 0)
        self.is_me = bool(uid) and uid == int(getattr(server_page, "my_user_id", 0) or 0)

    def exec_menu(self, global_pos):
        menu = AccessibleMenu(self.parent)
        self.build_menu(menu)
        menu.exec(global_pos)

    def _changed(self):
        if self._on_change is not None:
            try:
                self._on_change()
            except Exception:
                pass

    def _user_channel_id(self):
        """The channel the user is in (they may not be in ours)."""
        try:
            cid = int(self.user.get("channel_id", 0) or 0)
        except (TypeError, ValueError):
            cid = 0
        return cid or self.server_page.current_channel_id

    def build_menu(self, menu):
        s = self.server_page.main_window.settings_store
        uid = self.user.get("user_id", 0)
        can_moderate = bool(
            self.server_page
            and (self.server_page.is_admin or self.server_page.user_type == 2))

        channel = self.user.get("channel_id", 0)
        rights = self.server_page.moderation_actions(channel) if self.independent else set()

        if self.independent and uid and channel and ("operator" in rights or self.is_me):
            operators = self._session.channel_details(channel).get("operators", ())
            enable = uid not in operators
            needs_password = "operator" not in rights
            label = "Grant channel operator" if enable else "Remove channel operator"
            if needs_password:
                label += " with password"
            action = menu.addAction(label)
            action.triggered.connect(lambda: self._operator(enable, needs_password))

        # Always show the moderation structure on other people's profiles;
        # entries are greyed out when your account lacks the permission.
        if not self.is_me and uid:
            can_select_move = not self.independent or "move" in rights
            sel_action = menu.addAction(tr(s, "Select for Move"))
            sel_action.setCheckable(True)
            sel_action.setChecked(bool(self.server_page.is_selected_for_move(uid)))
            sel_action.setEnabled(can_select_move)
            if can_select_move:
                sel_action.triggered.connect(self._toggle_selected_for_move)
            menu.addSeparator()

        menu.addAction(tr(s, "User Information")).triggered.connect(self._show_user_info)

        menu.addAction(tr(s, "Message")).triggered.connect(self._open_dm)

        vol_action = menu.addAction(tr(s, "Volume"))
        vol_action.triggered.connect(self._show_volume_dialog)

        mute_menu = AccessibleMenu(tr(s, "Mute"), menu)
        menu.addMenu(mute_menu)
        voice_action = mute_menu.addAction(tr(s, "Mute Voice"))
        voice_action.setCheckable(True)
        voice_action.setChecked(self._stream_muted("voice"))
        voice_action.triggered.connect(lambda checked: self._set_stream_mute("voice", checked))

        media_action = mute_menu.addAction(tr(s, "Mute Media File"))
        media_action.setCheckable(True)
        media_action.setChecked(self._stream_muted("media"))
        media_action.triggered.connect(lambda checked: self._set_stream_mute("media", checked))

        if not self.is_me and uid:
            menu.addSeparator()
            subs_menu = AccessibleMenu(tr(s, "Subscriptions"), menu)
            menu.addMenu(subs_menu)
            mask = self.server_page.user_subscriptions(self.user, requested=True)
            for _key, bit, label in SUBSCRIPTION_ITEMS:
                sub_action = subs_menu.addAction(tr(s, label))
                sub_action.setCheckable(True)
                sub_action.setChecked(bool(mask & bit))
                sub_action.triggered.connect(
                    lambda checked=False, b=bit, lbl=label: self._toggle_subscription(b, lbl, checked))

            trans_action = menu.addAction(tr(s, "Transmission Control"))
            trans_action.setEnabled(not self.independent or bool(channel and "modify" in rights))
            trans_action.triggered.connect(self._show_transmission_control)

        if not self.is_me:
            menu.addSeparator()
            kick_menu = AccessibleMenu(tr(s, "Kick"), menu)
            menu.addMenu(kick_menu)
            actions = [
                (kick_menu.addAction(tr(s, "Kick From Channel")), self._kick_from_channel),
                (kick_menu.addAction(tr(s, "Kick and Ban From Channel")), self._kick_and_ban_from_channel),
                (kick_menu.addAction(tr(s, "Kick From Server")), self._kick_from_server),
                (kick_menu.addAction(tr(s, "Kick and Ban From Server")), self._kick_and_ban_from_server),
            ]
            allowed = [can_moderate] * 4
            if self.independent:
                allowed = [bool(channel and "room_kick" in rights),
                           bool(channel and {"room_kick", "room_ban"} <= rights),
                           "kick" in rights, {"kick", "ban"} <= rights]
            for (action, handler), enabled in zip(actions, allowed):
                action.setEnabled(enabled)
                if enabled:
                    action.triggered.connect(handler)

    def _operator(self, enable, needs_password):
        from PySide6.QtWidgets import QInputDialog, QLineEdit
        password = ""
        if needs_password:
            password, ok = QInputDialog.getText(self.parent, "Channel operator", "Operator password",
                                                QLineEdit.EchoMode.Password)
            if not ok or not password:
                return
        client = self._session
        uid = self.user["user_id"]
        current = self._current_participant()
        if not current:
            announce("Participant changed. Reopen the participant menu.")
            return
        try:
            client.set_channel_operator(self.user["channel_id"], uid, enable, password)
        except ValueError as exc:
            announce(str(exc))

    def _show_user_info(self):
        from PySide6.QtWidgets import QMessageBox
        s = self.server_page.main_window.settings_store
        u = self.user
        name = u.get("nickname", "") or u.get("username", "Unknown")
        info_lines = [
            f"Username: {u.get('username', 'N/A')}",
            f"Nickname: {u.get('nickname', 'N/A')}",
            f"User ID: {u.get('user_id', 'N/A')}",
            f"IP Address: {u.get('ip_address', 'N/A')}",
            f"Client: {u.get('client_name', 'N/A')}",
            f"Status Message: {u.get('status_message', '') or '(none)'}",
        ]
        QMessageBox.information(self.parent, tr(s, "User Info — {name}", name=name), "\n".join(info_lines))

    def _open_dm(self):
        u = self.user
        if self.independent:
            u = self._current_participant()
            if not u:
                announce("Participant changed. Reopen the participant menu.")
                return
        uid = u.get("user_id", 0)
        name = u.get("nickname", "") or u.get("username", "Unknown")
        if uid and self.server_page:
            self.server_page.open_dm(uid, name)

    def _show_transmission_control(self):
        if self.is_me or not self.server_page:
            return
        from .channel_dialogs import TransmissionControlDialog
        if self.independent and not self._moderation_target(True):
            return
        dlg = TransmissionControlDialog(self.parent, self.server_page, self.user)
        dlg.exec()

    def _show_volume_dialog(self):
        from PySide6.QtWidgets import (
            QDialog, QVBoxLayout, QHBoxLayout, QLabel, QSlider, QPushButton,
            QCheckBox, QGroupBox,
        )
        s = self.server_page.main_window.settings_store
        u = self.user
        if self.independent and not self._current_participant():
            announce("Participant changed. Reopen the participant menu.")
            return
        uid = u.get("user_id", 0)
        # The tile's user dict is a snapshot that can go stale; read the
        # live volume/stereo state from the SDK so the dialog always opens
        # at the user's actual current level.
        try:
            fresh = self._get_client().get_user(uid) if uid else None
        except Exception:
            fresh = None
        if fresh:
            u = {**u, **{k: v for k, v in fresh.items()
                         if k in ("volume_voice", "volume_media",
                                  "stereo_voice_left", "stereo_voice_right",
                                  "stereo_media_left", "stereo_media_right")}}
        volume_debug_log(
            f"open uid={uid} snapshot=({self.user.get('volume_voice')},"
            f"{self.user.get('volume_media')}) effective=({u.get('volume_voice')},"
            f"{u.get('volume_media')}) fetched={bool(fresh)}")
        name = u.get("nickname", "") or u.get("username", "Unknown")

        def to_pct(raw):
            # SDK volumes are PERMILLE GAIN where 1000 = normal (1.0x).
            # The official TeamTalk client uses an exponential percent
            # scale (0-100%) where the normal level maps to exactly 50%.
            # refVolume(percent) = 82.832 * exp(0.0508 * percent) - 50
            # refVolumeToPercent(volume) = ln((volume + 50) / 82.832) / 0.0508
            try:
                raw = int(raw) or 0
                if raw <= 0:
                    return 0
                pct = math.log((raw + 50) / 82.832) / 0.0508 + 0.5
                return max(0, min(100, int(pct)))
            except Exception:
                return 50

        def to_permille(pct):
            try:
                pct = max(0.0, min(100.0, float(pct)))
                if pct <= 0:
                    return 0
                raw = int(82.832 * math.exp(0.0508 * pct) - 50)
                return max(0, min(int(SOUND_VOLUME_MAX), raw))
            except Exception:
                return int(SOUND_VOLUME_DEFAULT)

        client_for_live = self._get_client()
        pending_media = {}
        if client_for_live is not None:
            pending_media = dict(getattr(client_for_live, "_pending_media_volume", {}) or {})

        dlg = QDialog(self.parent)
        dlg.setWindowTitle(tr(s, "Volume — {name}", name=name))
        dlg.setStyleSheet(f"background: {BG_SECONDARY}; color: {TEXT};")

        vlay = QVBoxLayout(dlg)
        vlay.setContentsMargins(16, 16, 16, 16)

        sections = {}
        for key, title_key in (("voice", "Voice Volume Settings"),
                               ("media", "Media File Volume Settings")):
            group = QGroupBox(tr(s, title_key), dlg)
            group.setStyleSheet(
                f"QGroupBox {{ color: {ACCENT}; font-weight: bold; }}"
                f"QGroupBox::title {{ subcontrol-origin: margin; left: 8px; }}")
            glay = QVBoxLayout(group)

            raw_field = "volume_voice" if key == "voice" else "volume_media"
            if key == "media" and uid in pending_media:
                # A previous media-volume change is still pending (their
                # media playback wasn't active). Show the requested level
                # so lowering doesn't appear to "snap back".
                start_raw = int(pending_media[uid] * 1000)
            else:
                start_raw = u.get(raw_field, SOUND_VOLUME_DEFAULT)
            start_pct = to_pct(start_raw)
            slider = QSlider(Qt.Orientation.Horizontal, group)
            slider.setAccessibleName(tr(s, "{stream} volume for {name}", stream=tr(s, title_key), name=name))
            slider.setAccessibleDescription(tr(s, "Adjust the volume level for this user"))
            slider.setRange(0, 100)
            slider.setValue(start_pct)
            glay.addWidget(slider)

            val_label = QLabel(f"{start_pct}%")
            val_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            glay.addWidget(val_label)
            slider.valueChanged.connect(lambda v, lbl=val_label: lbl.setText(f"{v}%"))

            stereo_row = QHBoxLayout()
            stereo_lbl = QLabel(tr(s, "Stereo Option:"))
            stereo_row.addWidget(stereo_lbl)
            lf = "stereo_voice_left" if key == "voice" else "stereo_media_left"
            rf = "stereo_voice_right" if key == "voice" else "stereo_media_right"
            mute_left_cb = QCheckBox(tr(s, "Mute left"))
            mute_left_cb.setChecked(not u.get(lf, True))
            mute_left_cb.setAccessibleName(tr(s, "{stream} mute left channel", stream=title_key))
            stereo_row.addWidget(mute_left_cb)
            mute_right_cb = QCheckBox(tr(s, "Mute right"))
            mute_right_cb.setChecked(not u.get(rf, True))
            mute_right_cb.setAccessibleName(tr(s, "{stream} mute right channel", stream=title_key))
            stereo_row.addWidget(mute_right_cb)
            stereo_row.addStretch()
            glay.addLayout(stereo_row)

            vlay.addWidget(group)
            sections[key] = (slider, mute_left_cb, mute_right_cb, start_pct,
                             mute_left_cb.isChecked(), mute_right_cb.isChecked())

        btn_row = QHBoxLayout()
        default_btn = QPushButton(tr(s, "Default"))
        ok_btn = QPushButton(tr(s, "OK"))
        cancel_btn = QPushButton(tr(s, "Cancel"))
        btn_row.addWidget(default_btn)
        btn_row.addStretch()
        btn_row.addWidget(ok_btn)
        btn_row.addWidget(cancel_btn)
        vlay.addLayout(btn_row)

        reset_requested = False

        def reset_defaults():
            nonlocal reset_requested
            reset_requested = True
            for slider, ml, mr, *_ in sections.values():
                slider.setValue(to_pct(SOUND_VOLUME_DEFAULT))
                ml.setChecked(False)
                mr.setChecked(False)
                slider.setFocus()

        default_btn.clicked.connect(reset_defaults)

        def apply_all():
            client = self._get_client()
            if self.independent and not self._current_participant():
                announce(tr(s, "Participant or channel changed. Reopen the participant menu."))
                dlg.reject()
                return
            if client and uid:
                for key, (slider, ml, mr, initial_pct, initial_left, initial_right) in sections.items():
                    pct = int(slider.value())
                    raw = to_permille(pct)
                    fraction = raw / 1000.0
                    vol_field = "volume_voice" if key == "voice" else "volume_media"
                    lf = "stereo_voice_left" if key == "voice" else "stereo_media_left"
                    rf = "stereo_voice_right" if key == "voice" else "stereo_media_right"
                    if not self.independent or reset_requested or pct != initial_pct:
                        ok = client.set_user_volume(uid, fraction, stream=key)
                        volume_debug_log(f"apply uid={uid} stream={key} pct={pct} raw={raw} tt_ok={ok}")
                        self.user[vol_field] = raw
                    if (not self.independent or reset_requested or
                            (ml.isChecked(), mr.isChecked()) != (initial_left, initial_right)):
                        client.set_user_stereo(uid, stream=key, mute_left=ml.isChecked(), mute_right=mr.isChecked())
                        self.user[lf] = not ml.isChecked()
                        self.user[rf] = not mr.isChecked()
            # Volumes are deliberately NOT remembered between sessions
            # (official TeamTalk behaviour), so nothing is stored here.
            dlg.accept()

        ok_btn.clicked.connect(apply_all)
        ok_btn.setDefault(True)
        cancel_btn.clicked.connect(dlg.reject)
        dlg.exec()

    def _stream_muted(self, stream):
        if self.independent:
            current = self._current_participant()
            field = "is_media_muted" if stream == "media" else "is_muted"
            return bool(current and current.get(field, False))
        pref = {}
        if self.server_page is not None:
            pref = self.server_page.user_audio_pref(self.user)
        if stream == "media":
            return bool(pref.get("muted_media", False))
        if "muted_voice" in pref:
            return bool(pref.get("muted_voice", False))
        if "muted" in pref:
            return bool(pref.get("muted", False))
        return bool(self.user.get("is_muted", False))

    def _set_stream_mute(self, stream, muted=None):
        uid = self.user.get("user_id", 0)
        name = self.user.get("nickname", "") or self.user.get("username", "Unknown")
        client = self._get_client()
        if client and uid:
            if self.independent and not self._current_participant():
                announce("Participant changed. Reopen the participant menu.")
                return
            if muted is None:
                muted = not self._stream_muted(stream)
            if client.set_user_muted(uid, muted, stream=stream) is False:
                announce(tr(self.server_page.main_window.settings_store, "Could not change this client's mute state."))
                return
            if self.server_page is not None and not self.independent:
                if stream == "media":
                    self.server_page.save_user_audio_pref(self.user, muted_media=muted)
                else:
                    self.server_page.save_user_audio_pref(self.user, muted_voice=muted)
            s = self.server_page.main_window.settings_store
            if stream == "media":
                key = "Media file muted for {name}." if muted else "Media file unmuted for {name}."
            else:
                key = "Voice muted for {name}." if muted else "Voice unmuted for {name}."
            announce(tr(s, key, name=name))
            if self.independent:
                self.server_page.on_user_update(client.get_user(uid) or {})
            else:
                self._changed()

    def _toggle_subscription(self, bit, label, enabled=None):
        sp = self.server_page
        if sp is None or self.is_me:
            return
        if self.independent and not self._current_participant():
            announce("Participant changed. Reopen the participant menu.")
            return
        mask = sp.toggle_user_subscription(self.user, bit, enabled)
        name = self.user.get("nickname", "") or self.user.get("username", "Unknown")
        s = sp.main_window.settings_store
        if mask is None:
            announce(tr(s, "Could not change this client's subscription."))
            return
        key = "{label} from {name} enabled" if mask & bit else "{label} from {name} disabled"
        if self.independent:
            key = "Requested enabling {label} from {name}." if mask & bit else "Requested disabling {label} from {name}."
        announce(tr(s, key, label=tr(s, label), name=name))

    def _toggle_selected_for_move(self):
        sp = self.server_page
        if not sp or self.is_me:
            return
        if self.independent and not self._current_participant():
            announce("Participant changed. Reopen the participant menu.")
            return
        selected = sp.toggle_select_for_move(self.user)
        self._changed()
        s = sp.main_window.settings_store
        name = self.user.get("nickname", "") or self.user.get("username", "Unknown")
        if selected:
            key = "{name} selected for move"
        else:
            key = "{name} removed from move selection"
        announce(tr(s, key, name=name))

    def _get_client(self):
        if self.server_page:
            return self.server_page.main_window.client
        return None

    def _current_participant(self):
        client = self._get_client()
        current = client.get_user(self.user.get("user_id", 0)) if client and client is self._session else None
        return current if same_participant(self.user, current) else None

    def _moderation_target(self, channel_scope):
        client = self._get_client()
        if not self.independent:
            return client
        current = self._current_participant()
        if (not current
                or (channel_scope and (not current.get("channel_id")
                                       or current["channel_id"] != self.user.get("channel_id")))):
            announce("Participant or channel changed. Reopen the participant menu.")
            return None
        return client

    def _kick_and_ban(self, channel_scope):
        from PySide6.QtWidgets import QMessageBox
        s = self.server_page.main_window.settings_store
        u = self.user
        name = u.get("nickname", "") or u.get("username", "Unknown")
        uid = u.get("user_id", 0)
        client = self._moderation_target(channel_scope)
        if client and uid:
            if self.independent:
                scope = "this channel" if channel_scope else "this server"
                if QMessageBox.question(self.parent, "Kick and ban",
                    f"Kick {display_name(u)} and ban their IP address from {scope}? "
                    "Other clients sharing this IP address may also be unable to join.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    return
                client = self._moderation_target(channel_scope)
                if not client:
                    return
            try:
                if channel_scope:
                    ch_id = self._user_channel_id()
                    client.ban_user(uid, ch_id)
                    client.kick_user(uid, ch_id)
                else:
                    client.ban_user_from_server(uid)
                    client.kick_user_from_server(uid)
            except Exception as exc:
                QMessageBox.warning(self.parent, tr(s, "Kick"), str(exc))
                return
            if self.independent:
                return
            if channel_scope:
                key = "Kicked and banned {name} from channel."
            else:
                key = "Kicked and banned {name} from server."
            QMessageBox.information(self.parent, tr(s, "Kick"), tr(s, key, name=name))

    def _kick_from_channel(self):
        from PySide6.QtWidgets import QMessageBox
        s = self.server_page.main_window.settings_store
        u = self.user
        name = u.get("nickname", "") or u.get("username", "Unknown")
        uid = u.get("user_id", 0)
        client = self._moderation_target(True)
        if client and uid:
            ch_id = self._user_channel_id()
            client.kick_user(uid, ch_id)
            if self.independent:
                return
            QMessageBox.information(self.parent, tr(s, "Kick"), tr(s, "Kicked {name} from channel.", name=name))

    def _kick_from_server(self):
        from PySide6.QtWidgets import QMessageBox
        s = self.server_page.main_window.settings_store
        u = self.user
        name = u.get("nickname", "") or u.get("username", "Unknown")
        uid = u.get("user_id", 0)
        client = self._moderation_target(False)
        if client and uid:
            client.kick_user_from_server(uid)
            if self.independent:
                return
            QMessageBox.information(self.parent, tr(s, "Kick"), tr(s, "Kicked {name} from server.", name=name))

    def _kick_and_ban_from_channel(self):
        self._kick_and_ban(channel_scope=True)

    def _kick_and_ban_from_server(self):
        self._kick_and_ban(channel_scope=False)
