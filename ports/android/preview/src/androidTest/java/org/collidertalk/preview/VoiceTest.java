package org.collidertalk.preview;

import androidx.test.ext.junit.runners.AndroidJUnit4;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import java.util.Arrays;
import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class VoiceTest {
    @Test public void voicePermissionAndEncryptedKeyAreRequired() throws Exception {
        VoiceState voice = new VoiceState();
        voice.update(new JSONObject("{\"event\":\"teamtalk\",\"fields\":{\"userid\":7}}"));
        voice.update(new JSONObject("{\"event\":\"accepted\",\"fields\":{\"usertype\":1,\"userrights\":4096}}"));
        voice.update(new JSONObject("{\"event\":\"addchannel\",\"voice_samples\":960,\"media_ready\":false,\"fields\":{\"chanid\":1,\"audiocodec\":\"fixture\"}}"));
        voice.update(new JSONObject("{\"event\":\"joined\",\"media_ready\":false,\"fields\":{\"chanid\":1}}"));
        assertEquals(0, voice.samples());
        assertFalse(voice.canTransmit());
        voice.update(new JSONObject("{\"event\":\"updatechannel\",\"media_ready\":true,\"fields\":{\"chanid\":1,\"type\":4,\"voiceusers\":\"[7]\"}}"));
        assertEquals(960, voice.samples());
        assertTrue(voice.canTransmit());
        voice.update(new JSONObject("{\"event\":\"updatechannel\",\"media_ready\":true,\"fields\":{\"chanid\":1,\"voiceusers\":\"[]\"}}"));
        assertFalse(voice.canTransmit());
        voice.update(new JSONObject("{\"event\":\"left\",\"fields\":{\"chanid\":1}}"));
        assertEquals(0, voice.samples());
    }

    @Test public void syntheticMonoAndStereoMixWithoutClippingWrap() {
        short[] mixed = MobileAudio.mix(2, Arrays.asList(new short[]{1000, -20000},
                new short[]{2000, 3000, -20000, 1000}));
        assertArrayEquals(new short[]{3000, 4000, Short.MIN_VALUE, -19000}, mixed);
    }
}
