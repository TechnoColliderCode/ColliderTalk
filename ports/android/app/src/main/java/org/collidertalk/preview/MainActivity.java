package org.collidertalk.preview;

import android.app.Activity;
import android.Manifest;
import android.content.pm.PackageManager;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.widget.ArrayAdapter;
import android.widget.AdapterView;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;

import org.json.JSONObject;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.Map;

/** Native Android controls with standard accessibility and keyboard semantics. */
public final class MainActivity extends Activity {
    private LinearLayout content, loginForm, sessionForm;
    private EditText host, tcpPort, udpPort, nickname, username, password, channelPassword, message, history;
    private CheckBox encryption, deafen;
    private TextView status, currentChannel, roster;
    private Spinner channels, destination;
    private Button connect, disconnect, join, leave, send, microphone;
    private final Map<Integer, JSONObject> rooms = new LinkedHashMap<>();
    private final Map<Integer, JSONObject> users = new LinkedHashMap<>();
    private final Map<String, StringBuilder> fragments = new HashMap<>();
    private final Map<String, ArrayList<String>> messages = new HashMap<>();
    private String displayedConversation = "";
    private MobileConnection connection;
    private MobileAudio audio;
    private AudioManager audioManager;
    private AudioFocusRequest focusRequest;
    private int voiceSamples, voiceChannel, permissionGeneration = -1, permissionChannel;
    private boolean voiceAllowed, micEnabled;
    private int generation, joined, self;
    private boolean accepted;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        ScrollView scroll = new ScrollView(this);
        content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        int margin = (int) (16 * getResources().getDisplayMetrics().density);
        content.setPadding(margin, margin, margin, margin);
        scroll.addView(content);
        setContentView(scroll);
        heading(content, "ColliderTalk");
        status = text(content, "Disconnected. Android connection and chat preview.");
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        loginForm = section();
        heading(loginForm, "Connect to a server");
        host = input(loginForm, "Server address", "", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        tcpPort = input(loginForm, "TCP port", "10333", InputType.TYPE_CLASS_NUMBER);
        udpPort = input(loginForm, "UDP port", "10333", InputType.TYPE_CLASS_NUMBER);
        encryption = new CheckBox(this);
        encryption.setText("Use encrypted connection");
        loginForm.addView(encryption);
        nickname = input(loginForm, "Nickname", "", InputType.TYPE_CLASS_TEXT);
        username = input(loginForm, "Username", "", InputType.TYPE_CLASS_TEXT);
        password = input(loginForm, "Password", "", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        connect = button(loginForm, "Connect", this::connect);
        disconnect = button(content, "Disconnect", () -> disconnect("Disconnected."));
        disconnect.setEnabled(false);

        sessionForm = section();
        heading(sessionForm, "Voice controls");
        microphone = button(sessionForm, "Unmute microphone", this::toggleMic);
        deafen = new CheckBox(this);
        deafen.setText("Deafen");
        deafen.setOnCheckedChangeListener((button, enabled) -> {
            if (enabled) mute();
            else if (audio != null && voiceSamples > 0 &&
                    audioManager.requestAudioFocus(focusRequest) != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) {
                deafen.setChecked(true);
                status.setText("Audio focus is unavailable. Voice remains deafened.");
                return;
            }
            if (audio != null) audio.deafen(enabled);
            updateMicrophone();
        });
        sessionForm.addView(deafen);
        audioManager = getSystemService(AudioManager.class);
        focusRequest = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
                .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                .setOnAudioFocusChangeListener(change -> {
                    if (change < 0 && connection != null) {
                        deafen.setChecked(true);
                        status.setText("Audio focus was lost. Voice is deafened and the microphone is muted.");
                    }
                }).build();
        heading(sessionForm, "Channels");
        currentChannel = text(sessionForm, "No channel joined");
        channels = spinner(sessionForm, "Available channels");
        channelPassword = input(sessionForm, "Channel password", "", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        join = button(sessionForm, "Join selected channel", () -> {
            Choice room = (Choice) channels.getSelectedItem();
            if (room != null && connection != null) {
                connection.join(room.id, channelPassword.getText().toString());
                channelPassword.setText("");
            }
        });
        leave = button(sessionForm, "Leave channel", () -> { if (connection != null) connection.leave(); });
        heading(sessionForm, "People in current channel");
        roster = text(sessionForm, "No people");
        heading(sessionForm, "Messages");
        history = input(sessionForm, "Chat history", "", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        history.setMinLines(5);
        history.setMaxLines(8);
        history.setKeyListener(null);
        history.setTextIsSelectable(true);
        history.setFocusable(true);
        destination = spinner(sessionForm, "Message recipient");
        destination.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
            @Override public void onItemSelected(AdapterView<?> parent, View view, int position, long id) { showHistory(); updateSend(); }
            @Override public void onNothingSelected(AdapterView<?> parent) { showHistory(); updateSend(); }
        });
        message = input(sessionForm, "Message", "", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        send = button(sessionForm, "Send message", this::send);
        sessionForm.setVisibility(View.GONE);
        refresh();
        host.requestFocus();
    }

    private LinearLayout section() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        content.addView(layout);
        return layout;
    }

    private TextView text(LinearLayout parent, String value) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(16);
        parent.addView(view);
        return view;
    }

    private void heading(LinearLayout parent, String value) {
        TextView view = text(parent, value);
        view.setTextSize(22);
        if (android.os.Build.VERSION.SDK_INT >= 28) view.setAccessibilityHeading(true);
    }

    private EditText input(LinearLayout parent, String label, String value, int type) {
        TextView title = text(parent, label);
        EditText edit = new EditText(this);
        edit.setId(View.generateViewId());
        title.setLabelFor(edit.getId());
        edit.setInputType(type);
        edit.setText(value);
        edit.setSaveEnabled(false);
        parent.addView(edit);
        return edit;
    }

    private Spinner spinner(LinearLayout parent, String label) {
        TextView title = text(parent, label);
        Spinner spinner = new Spinner(this);
        spinner.setId(View.generateViewId());
        title.setLabelFor(spinner.getId());
        parent.addView(spinner);
        return spinner;
    }

    private Button button(LinearLayout parent, String label, Runnable action) {
        Button button = new Button(this);
        button.setText(label);
        button.setOnClickListener(view -> action.run());
        parent.addView(button);
        return button;
    }

    private int port(EditText input) {
        try {
            int value = Integer.parseInt(input.getText().toString());
            if (value > 0 && value <= 65535) return value;
        } catch (NumberFormatException ignored) { }
        input.setError("Enter a port from 1 to 65535");
        input.requestFocus();
        return 0;
    }

    private void connect() {
        String address = host.getText().toString().trim();
        if (address.isEmpty()) {
            host.setError("Enter a server address");
            host.requestFocus();
            return;
        }
        int tcp = port(tcpPort);
        if (tcp == 0) return;
        int udp = port(udpPort);
        if (udp == 0) return;
        if (connection != null) return;
        int attempt = ++generation;
        status.setText("Connecting…");
        connect.setEnabled(false);
        disconnect.setEnabled(true);
        MobileAudio devices = new MobileAudio(error -> runOnUiThread(() -> {
            if (generation == attempt) {
                if (error.startsWith("Microphone")) mute();
                status.setText(error);
            }
        }));
        audio = devices;
        connection = new MobileConnection(frame -> runOnUiThread(() -> {
            if (generation == attempt && connection != null) event(frame);
        }), error -> runOnUiThread(() -> {
            if (generation == attempt) disconnect(error);
        }), devices::packet);
        connection.connect(address, tcp, udp, encryption.isChecked(), nickname.getText().toString(),
                username.getText().toString(), password.getText().toString());
        password.setText("");
    }

    private void disconnect(String reason) {
        ++generation;
        mute();
        if (connection != null) connection.close();
        connection = null;
        if (audio != null) audio.close();
        audio = null;
        audioManager.abandonAudioFocusRequest(focusRequest);
        voiceSamples = voiceChannel = 0;
        permissionGeneration = -1;
        voiceAllowed = false;
        deafen.setChecked(false);
        updateMicrophone();
        accepted = false;
        joined = self = 0;
        rooms.clear();
        users.clear();
        fragments.clear();
        messages.clear();
        displayedConversation = "";
        history.setText("");
        message.setText("");
        sessionForm.setVisibility(View.GONE);
        loginForm.setVisibility(View.VISIBLE);
        connect.setEnabled(true);
        disconnect.setEnabled(false);
        status.setText(reason);
        connect.requestFocus();
    }

    private void event(JSONObject event) {
        JSONObject fields = event.optJSONObject("fields");
        if (fields == null) return;
        int channel = fields.optInt("chanid"), user = fields.optInt("userid");
        switch (event.optString("event")) {
            case "teamtalk": self = user; return;
            case "voice_state":
                int samples = fields.optInt("samples"), room = fields.optInt("channel");
                boolean allowed = fields.optBoolean("can_transmit");
                if (voiceSamples != samples || voiceChannel != room) {
                    mute();
                    voiceSamples = samples;
                    voiceChannel = room;
                    audio.deafen(true);
                    audio.profile(samples);
                    if (samples == 0) audioManager.abandonAudioFocusRequest(focusRequest);
                    else if (audioManager.requestAudioFocus(focusRequest) != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) {
                        deafen.setChecked(true);
                        status.setText("Audio focus is unavailable. Voice is deafened.");
                    } else audio.deafen(deafen.isChecked());
                }
                voiceAllowed = allowed;
                if (!allowed) mute();
                updateMicrophone();
                return;
            case "accepted":
                accepted = true;
                if (user > 0) self = user;
                loginForm.setVisibility(View.GONE);
                sessionForm.setVisibility(View.VISIBLE);
                status.setText("Signed in. Choose a channel.");
                channels.requestFocus();
                break;
            case "addchannel": case "updatechannel": merge(rooms, channel, fields); break;
            case "removechannel": rooms.remove(channel); break;
            case "loggedin": case "adduser": case "updateuser": merge(users, user, fields); break;
            case "removeuser":
                if (users.containsKey(user)) {
                    try { users.get(user).put("chanid", "0"); } catch (Exception ignored) { }
                }
                break;
            case "loggedout": users.remove(user); break;
            case "joined":
                joined = channel;
                status.setText("Joined " + channelName(channel));
                break;
            case "left": case "kicked":
                joined = 0;
                status.setText("Left channel.");
                break;
            case "messagedeliver": receiveMessage(fields); return;
            case "error":
                String detail = fields.optString("message", fields.optString("msg", "Server rejected the command"));
                String reason = detail + " (" + fields.optString("number", "unknown") + ")";
                if (!accepted) disconnect(reason);
                else status.setText(reason);
                return;
            default: return;
        }
        refresh();
    }

    private void merge(Map<Integer, JSONObject> map, int id, JSONObject fields) {
        if (id <= 0) return;
        JSONObject previous = map.computeIfAbsent(id, key -> new JSONObject());
        // Keep only display and routing metadata, never raw account credentials.
        for (String key : new String[]{"name", "channel", "parentid", "nickname", "username", "chanid"}) {
            if (fields.has(key)) {
                try { previous.put(key, fields.get(key)); } catch (Exception ignored) { }
            }
        }
    }

    private String channelName(int id) {
        ArrayList<String> path = new ArrayList<>();
        HashSet<Integer> visited = new HashSet<>();
        while (id > 0 && visited.add(id)) {
            JSONObject room = rooms.get(id);
            if (room == null) return "Channel " + id;
            int parent = room.optInt("parentid");
            if (parent > 0) path.add(0, room.optString("name", room.optString("channel", "Channel " + id)));
            id = parent;
        }
        return "/" + String.join("/", path);
    }

    private String userName(int id) {
        JSONObject user = users.get(id);
        if (user == null) return "User " + id;
        return user.optString("nickname", user.optString("username", "User " + id));
    }

    private static final class Choice {
        final int id;
        final String label;
        Choice(int id, String label) { this.id = id; this.label = label; }
        @Override public String toString() { return label; }
    }

    private void choices(Spinner spinner, ArrayList<Choice> values) {
        boolean unchanged = spinner.getCount() == values.size();
        for (int i = 0; unchanged && i < values.size(); i++) {
            Choice previous = (Choice) spinner.getItemAtPosition(i);
            Choice next = values.get(i);
            unchanged = previous.id == next.id && previous.label.equals(next.label);
        }
        if (unchanged) return;
        Choice old = (Choice) spinner.getSelectedItem();
        ArrayAdapter<Choice> adapter = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item, values);
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        spinner.setAdapter(adapter);
        if (old != null) {
            for (int i = 0; i < values.size(); i++) {
                if (values.get(i).id == old.id) { spinner.setSelection(i); break; }
            }
        }
    }

    private void refresh() {
        ArrayList<Choice> roomChoices = new ArrayList<>(), recipients = new ArrayList<>();
        ArrayList<String> people = new ArrayList<>();
        for (int id : rooms.keySet()) roomChoices.add(new Choice(id, channelName(id)));
        if (joined != 0) recipients.add(new Choice(0, "Current channel"));
        if (accepted) recipients.add(new Choice(-1, "Broadcast messages"));
        for (Map.Entry<Integer, JSONObject> entry : users.entrySet()) {
            int id = entry.getKey();
            String name = userName(id);
            if (entry.getValue().optInt("chanid") == joined && joined != 0) people.add(name);
            if (id != self) recipients.add(new Choice(id, "Private message to " + name));
        }
        choices(channels, roomChoices);
        choices(destination, recipients);
        showHistory();
        currentChannel.setText(joined == 0 ? "No channel joined" : "Current channel: " + channelName(joined));
        roster.setText(people.isEmpty() ? "No people" : String.join("\n", people));
        join.setEnabled(accepted && !roomChoices.isEmpty());
        leave.setEnabled(accepted && joined != 0);
        updateSend();
        updateMicrophone();
    }

    private void updateMicrophone() {
        microphone.setEnabled(accepted && voiceSamples > 0 && voiceAllowed && !deafen.isChecked());
        microphone.setText(micEnabled ? "Mute microphone" : "Unmute microphone");
    }

    private void toggleMic() {
        if (micEnabled) { mute(); return; }
        if (connection == null || voiceSamples == 0 || !voiceAllowed || deafen.isChecked()) return;
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            permissionGeneration = generation;
            permissionChannel = voiceChannel;
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 1);
            return;
        }
        enableMic();
    }

    private void enableMic() {
        MobileConnection active = connection;
        if (active == null || audio == null || !voiceAllowed || voiceSamples == 0 || deafen.isChecked()) return;
        if (audioManager.requestAudioFocus(focusRequest) != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) {
            status.setText("Audio focus is unavailable. The microphone remains muted.");
            return;
        }
        active.transmit(true);
        micEnabled = audio.startMic(active::captured);
        if (!micEnabled) active.transmit(false);
        updateMicrophone();
    }

    private void mute() {
        if (connection != null) connection.transmit(false);
        if (audio != null) audio.stopMic();
        micEnabled = false;
        updateMicrophone();
    }

    @Override public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(requestCode, permissions, results);
        if (requestCode == 1) {
            boolean current = permissionGeneration == generation && permissionChannel == voiceChannel;
            permissionGeneration = -1;
            if (current && results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) enableMic();
            else if (current) status.setText("Microphone permission was denied. The microphone remains muted.");
        }
    }

    private void updateSend() {
        if (send == null) return;
        Choice choice = (Choice) destination.getSelectedItem();
        send.setEnabled(accepted && choice != null && choice.id >= 0);
    }

    private void send() {
        Choice choice = (Choice) destination.getSelectedItem();
        String value = message.getText().toString();
        if (connection == null || choice == null || choice.id < 0 || value.trim().isEmpty()) return;
        connection.message(joined, choice.id, value);
        message.setText("");
        message.requestFocus();
    }

    private void receiveMessage(JSONObject fields) {
        int type = fields.optInt("type"), sender = fields.optInt("srcuserid");
        int channel = fields.optInt("chanid"), recipient = fields.optInt("destuserid");
        String key = type + ":" + sender + ":" + channel + ":" + recipient;
        if (!fragments.containsKey(key) && fragments.size() >= 100) fragments.clear();
        StringBuilder part = fragments.computeIfAbsent(key, ignored -> new StringBuilder());
        part.append(fields.optString("content"));
        if (part.length() > 65536) { fragments.remove(key); return; }
        if (fields.optInt("more") == 1) return;
        fragments.remove(key);
        String prefix = type == 1 ? "Private from " : type == 3 ? "Broadcast from " : channelName(channel) + " — ";
        String conversation = type == 1 ? "user:" + (sender == self ? recipient : sender)
                : type == 3 ? "broadcast" : "channel:" + channel;
        ArrayList<String> lines = messages.computeIfAbsent(conversation, ignored -> new ArrayList<>());
        lines.add(prefix + userName(sender) + ": " + part);
        if (lines.size() > 300) lines.remove(0);
        if (conversation.equals(displayedConversation)) showHistory();
        status.setText((type == 1 ? "New private message from " : "New message from ") + userName(sender));
    }

    private void showHistory() {
        Choice choice = (Choice) destination.getSelectedItem();
        String conversation = choice == null ? "" : choice.id == 0 ? "channel:" + joined
                : choice.id == -1 ? "broadcast" : "user:" + choice.id;
        boolean same = conversation.equals(displayedConversation);
        int selection = history.getSelectionStart();
        int end = history.getSelectionEnd();
        ArrayList<String> lines = messages.get(conversation);
        String value = lines == null ? "" : String.join("\n", lines);
        displayedConversation = conversation;
        if (value.contentEquals(history.getText())) return;
        history.setText(value);
        if (same && history.hasFocus() && selection >= 0 && end >= 0) {
            history.setSelection(Math.min(selection, history.length()), Math.min(end, history.length()));
        }
    }

    @Override protected void onStop() {
        super.onStop();
        if (connection != null) disconnect("Disconnected when the preview left the foreground.");
    }
}
