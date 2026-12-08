"""Publish finite AMQP lab work, consume it, or expose queue depth to Prometheus."""
import os
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pika

queues = ("ready", "mixed", "promready", "promhold")
role = os.environ["ROLE"]
params = pika.ConnectionParameters(
    "insights-step2-broker",
    credentials=pika.PlainCredentials(os.environ["LOGIN"], os.environ["PASS"]),
    connection_attempts=30,
    # Give a cold broker time to start before the finite publisher Job retries.
    retry_delay=20 if role == "publish" else 2,
)
connection = pika.BlockingConnection(params)
channel = connection.channel()


def depth(queue):
    return channel.queue_declare(queue=queue, durable=True).method.message_count


class Metrics(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_error(404)
            return
        ready = depth("promready")
        control = 100 * depth("promhold") / 32
        body = f"step2_ready_items {ready}\nstep2_test_percentage {control}\n".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.end_headers()
        self.wfile.write(body)


if role == "publish":
    end = time.monotonic() + 1800
    while time.monotonic() < end:
        goal = 28 if int(time.time() // 25) % 2 else 26
        for queue in queues:
            for _ in range(max(0, goal - depth(queue))):
                channel.basic_publish("", queue, b"work")
        connection.sleep(2)
    connection.close()
elif role == "export":
    HTTPServer(("", 8080), Metrics).serve_forever()
else:
    queue = os.environ["QUEUE"]
    depth(queue)
    while True:
        method, _, _ = channel.basic_get(queue)
        if method:
            connection.sleep(8)
            channel.basic_ack(method.delivery_tag)
        else:
            connection.sleep(1)
