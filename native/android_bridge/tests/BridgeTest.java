import org.collidertalk.transport.TransportSession;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

public class BridgeTest {
    private static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    public static void main(String[] args) throws Exception {
        String message = "Café 世界 😀";
        try (ServerSocket server = new ServerSocket(0, 1, InetAddress.getByName("127.0.0.1"));
             TransportSession transport = new TransportSession()) {
            require(transport.request("{\"op\":\"poll\"}").contains("not connected"), "Disconnected response");
            FutureTask<String> received = new FutureTask<>(() -> {
                try (Socket peer = server.accept()) {
                    peer.setSoTimeout(5000);
                    peer.getOutputStream().write("teamtalk userid=7 usertimeout=60\r\n".getBytes(StandardCharsets.UTF_8));
                    var reader = new BufferedReader(new InputStreamReader(peer.getInputStream(), StandardCharsets.UTF_8));
                    String line = reader.readLine();
                    peer.getOutputStream().write(("messagedeliver content=\"" + message + "\"\r\n").getBytes(StandardCharsets.UTF_8));
                    return line;
                }
            });
            Thread fixture = new Thread(received);
            fixture.setDaemon(true);
            fixture.start();
            String hello = transport.request("{\"op\":\"connect\",\"host\":\"127.0.0.1\",\"port\":" +
                    server.getLocalPort() + ",\"tls\":false}");
            require(hello.contains("\"userid\":\"7\""), hello);
            String sent = transport.request("{\"op\":\"send\",\"command\":\"message\",\"fields\":{\"content\":\"" +
                    message + "\"}}");
            require(sent.contains("\"result\":null"), sent);
            require(received.get(5, TimeUnit.SECONDS).equals("message content=\"" + message + "\""), "UTF-8 send");
            String event = transport.request("{\"op\":\"poll\"}");
            require(event.contains(message), "UTF-8 receive: " + event);
            try {
                transport.request("{}\u0000{}");
                throw new AssertionError("Embedded NUL accepted");
            } catch (IllegalArgumentException expected) { }
            transport.close();
            transport.close();
            try {
                transport.request("{\"op\":\"poll\"}");
                throw new AssertionError("Closed session accepted request");
            } catch (IllegalStateException expected) { }
        }
        System.out.println("JNI bridge passed loopback Unicode, error, ABI and lifecycle checks.");
    }
}
