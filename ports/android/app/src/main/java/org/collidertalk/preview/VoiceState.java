package org.collidertalk.preview;

import org.json.JSONArray;
import org.json.JSONObject;
import java.util.HashMap;
import java.util.Map;

/** Server-authoritative voice profile, encryption readiness and transmission rights. */
final class VoiceState {
    private static final class Room {
        int samples, flags;
        boolean ready, restricted;
        JSONArray users = new JSONArray();
    }
    private final Map<Integer, Room> rooms = new HashMap<>();
    private int joined, self, accountType;
    private long rights;

    void update(JSONObject event) {
        JSONObject fields = event.optJSONObject("fields");
        if (fields == null) return;
        int channel = fields.optInt("chanid");
        switch (event.optString("event")) {
            case "teamtalk": self = fields.optInt("userid"); break;
            case "accepted":
                if (fields.optInt("userid") > 0) self = fields.optInt("userid");
                accountType = fields.optInt("usertype");
                rights = fields.optLong("userrights");
                break;
            case "addchannel": case "updatechannel": case "joined":
                if (channel <= 0) break;
                Room room = rooms.computeIfAbsent(channel, ignored -> new Room());
                if (event.has("media_ready")) room.ready = event.optBoolean("media_ready");
                else room.ready = true;
                if (fields.has("audiocodec")) room.samples = event.optInt("voice_samples");
                if (fields.has("type")) room.flags = fields.optInt("type");
                if (fields.has("voiceusers") || fields.has("audiocodec")) {
                    try {
                        room.users = new JSONArray(fields.optString("voiceusers", "[]"));
                        room.restricted = false;
                    } catch (Exception error) { room.restricted = true; }
                }
                if ("joined".equals(event.optString("event"))) joined = channel;
                break;
            case "removechannel": rooms.remove(channel); break;
            case "left": case "kicked": case "logout": joined = 0; break;
        }
    }

    int samples() {
        Room room = rooms.get(joined);
        return room != null && room.ready && room.samples >= 120 && room.samples <= 5760 ? room.samples : 0;
    }

    boolean canTransmit() {
        Room room = rooms.get(joined);
        if (samples() == 0 || room == null || room.restricted || self <= 0 ||
                (accountType != 2 && (rights & 0x1000) == 0)) return false;
        boolean listed = false, everyone = false;
        for (int i = 0; i < room.users.length(); i++) {
            int user = room.users.optInt(i);
            listed |= user == self;
            everyone |= user == 4095;
        }
        return (room.flags & 4) != 0 ? listed || everyone : !listed;
    }

    int channel() { return joined; }
}
