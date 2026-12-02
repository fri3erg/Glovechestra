"""starts the proxy: mqtt subscriber + http server + coap server, all writing to influxdb.

run from the repo root:  python -m backend.proxy
settings come from .env (see .env.example).
"""

import asyncio
import logging
import os

import paho.mqtt.client as mqtt
import uvicorn
from dotenv import load_dotenv

from backend.common import contract as c
from backend.proxy.coap_server import start_coap
from backend.proxy.http_server import make_app
from backend.common.influx_sink import InfluxSink
from backend.proxy.service import Proxy

log = logging.getLogger("proxy")


def start_mqtt(proxy: Proxy, host: str, port: int) -> mqtt.Client:
    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("mqtt connect failed: %s", reason_code)
            return
        client.subscribe(f"{c.PREFIX}/#", qos=1)  # resubscribed on every reconnect
        log.info("mqtt connected to %s:%s", host, port)

    def on_message(client, userdata, msg):
        proxy.on_mqtt(msg.topic, msg.payload)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="gc-proxy")
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect_async(host, port, keepalive=30)
    client.loop_start()  # paho runs in its own thread; the sink is shared with the asyncio side
    return client


async def serve(proxy: Proxy, http_port: int, coap_port: int) -> None:
    coap = await start_coap(proxy, port=coap_port)
    log.info("coap on udp %s (%s), http on tcp %s", coap_port, ", ".join(coap.addresses), http_port)
    http = uvicorn.Server(uvicorn.Config(make_app(proxy), host="0.0.0.0", port=http_port,
                                         log_level="warning"))
    try:
        await http.serve()  # returns on ctrl+c
    finally:
        await coap.shutdown()


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("coap-server").setLevel(logging.WARNING)  # logs every block of a transfer at info
    sink = InfluxSink(os.environ["INFLUXDB_URL"], os.environ["INFLUXDB_TOKEN"],
                      os.environ["INFLUXDB_ORG"], os.environ["INFLUXDB_BUCKET"])
    proxy = Proxy(sink)
    client = start_mqtt(proxy, os.getenv("MQTT_HOST", "localhost"), int(os.getenv("MQTT_PORT", "1883")))
    try:
        asyncio.run(serve(proxy, int(os.getenv("PROXY_HTTP_PORT", "8080")),
                          int(os.getenv("PROXY_COAP_PORT", "5683"))))
    finally:
        client.loop_stop()
        client.disconnect()
        sink.close()
        log.info("stopped; %d bad messages dropped", proxy.rejected)


if __name__ == "__main__":
    main()
