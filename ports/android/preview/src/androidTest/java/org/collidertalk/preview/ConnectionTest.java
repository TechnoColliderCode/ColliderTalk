package org.collidertalk.preview;

import androidx.test.ext.junit.runners.AndroidJUnit4;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.collidertalk.transport.TransportSession;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.InetAddress;
import java.net.DatagramSocket;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.FutureTask;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class ConnectionTest {
    @Test public void sharedNativeConnectionAndUnicodeChat() throws Exception {
        try (TransportSession probe = new TransportSession()) {
            assertTrue(probe.request("{\"op\":\"poll\"}").contains("not connected"));
        }
        BlockingQueue<JSONObject> events = new LinkedBlockingQueue<>();
        BlockingQueue<String> errors = new LinkedBlockingQueue<>();
        InetAddress loopback = InetAddress.getByName("127.0.0.1");
        try (ServerSocket server = new ServerSocket(0, 1, loopback);
             DatagramSocket udp = new DatagramSocket(server.getLocalPort(), loopback);
             MobileConnection client = new MobileConnection(events::add, errors::add)) {
            FutureTask<String> fixture = new FutureTask<>(() -> {
                try (Socket socket = server.accept()) {
                    socket.setSoTimeout(8000);
                    var output = socket.getOutputStream();
                    var input = new BufferedReader(new InputStreamReader(socket.getInputStream(), StandardCharsets.UTF_8));
                    output.write("teamtalk userid=7 usertimeout=60\r\n".getBytes(StandardCharsets.UTF_8));
                    String login = input.readLine();
                    assertTrue(login.startsWith("login "));
                    assertTrue(login.contains("nickname=\"Fixture\""));
                    output.write(("accepted userid=7 usertype=1 userrights=4096\r\n"
                            + "addchannel chanid=1 parentid=0 name=\"\"\r\n").getBytes(StandardCharsets.UTF_8));
                    assertTrue(input.readLine().startsWith("join "));
                    output.write("joined chanid=1\r\n".getBytes(StandardCharsets.UTF_8));
                    String sent = input.readLine();
                    output.write("messagedeliver type=2 srcuserid=7 chanid=1 content=\"Café 世界 😀\"\r\n".getBytes(StandardCharsets.UTF_8));
                    return sent;
                }
            });
            new Thread(fixture).start();
            client.connect("127.0.0.1", server.getLocalPort(), server.getLocalPort(), false,
                    "Fixture", "test", "temporary");
            await(events, errors, "accepted");
            await(events, errors, "addchannel");
            client.join(1, "");
            await(events, errors, "joined");
            client.message(1, 0, "Café 世界 😀");
            assertEquals("Café 世界 😀", await(events, errors, "messagedeliver").getJSONObject("fields").getString("content"));
            assertTrue(fixture.get(8, TimeUnit.SECONDS).contains("Café 世界 😀"));
        }
    }

    private JSONObject await(BlockingQueue<JSONObject> queue, BlockingQueue<String> errors, String name) throws Exception {
        long end = System.nanoTime() + TimeUnit.SECONDS.toNanos(8);
        while (System.nanoTime() < end) {
            JSONObject event = queue.poll(100, TimeUnit.MILLISECONDS);
            if (event != null && name.equals(event.optString("event"))) return event;
            String failure = errors.poll();
            if (failure != null) throw new AssertionError(failure);
        }
        throw new AssertionError("Missing event: " + name);
    }
}
