"""Temporary TLS endpoint forwarding only to the test server on IPv4 loopback."""
import select
import socket
import ssl
import threading
import time


class Relay:
    def __init__(self, context, server_port):
        self.context = context
        self.delay = 0
        self.turn_delay = 0
        self.server_port = server_port
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.listener.listen(8)
        self.listener.settimeout(0.1)
        self.closed = threading.Event()
        self.workers = []
        self.established = 0
        self.thread = threading.Thread(target=self.accept, daemon=True)
        self.thread.start()

    def close(self):
        self.closed.set()
        self.thread.join(2)
        self.listener.close()
        for worker in self.workers:
            worker.join(3)

    def accept(self):
        while not self.closed.is_set():
            try:
                sock = self.listener.accept()[0]
            except socket.timeout:
                continue
            worker = threading.Thread(target=self.bridge, args=(sock, self.context), daemon=True)
            self.workers.append(worker)
            worker.start()

    def bridge(self, sock, context):
        with sock:
            sock.settimeout(2)
            try:
                with context.wrap_socket(sock, server_side=True) as secure, socket.create_connection(
                        ("127.0.0.1", self.server_port), timeout=2) as server:
                    self.established += 1
                    previous = None
                    while not self.closed.is_set():
                        readable = [secure] if secure.pending() else select.select([secure, server], [], [], .1)[0]
                        for src in readable:
                            block = src.recv(65536)
                            if not block:
                                return
                            # Delay the first block after each direction change, not every TLS record.
                            if self.turn_delay and src is not previous:
                                time.sleep(self.turn_delay)
                            previous = src
                            if self.delay and len(block) >= 8192:
                                time.sleep(self.delay)
                            (server if src is secure else secure).sendall(block)
            except (ConnectionError, ssl.SSLError, socket.timeout):
                return
