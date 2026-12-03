"""starts the web app: calibrate, record (step 11), train, map and live (step 15) pages.

run from the repo root:  python -m backend.webapp      then open http://localhost:8000
settings come from .env (see .env.example).
"""

import logging
import os
from pathlib import Path

import paho.mqtt.client as mqtt
import uvicorn
from dotenv import load_dotenv

from backend.agent import mapping as agent_mapping
from backend.common import contract as c
from backend.webapp.app import make_app
from backend.webapp.hub import Hub

log = logging.getLogger("webapp")


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    host, port = os.getenv("MQTT_HOST", "localhost"), int(os.getenv("MQTT_PORT", "1883"))

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="gc-webapp")
    if os.getenv("MQTT_USERNAME"):
        client.username_pw_set(os.environ["MQTT_USERNAME"], os.getenv("MQTT_PASSWORD"))
    hub = Hub(publish=lambda topic, payload, qos, retain: client.publish(topic, payload, qos=qos, retain=retain))

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("mqtt connect failed: %s", reason_code)
            return
        # retained status and config/state arrive at once, so the pages know every glove right away
        client.subscribe([(c.subscription(kind), 1) for kind in Hub.KINDS])
        log.info("mqtt connected to %s:%s", host, port)

    client.on_connect = on_connect
    client.on_message = lambda client, userdata, msg: hub.on_mqtt(msg.topic, msg.payload)
    client.connect_async(host, port, keepalive=30)
    client.loop_start()

    # localhost only by default: the pages can move the glove into collect mode and record
    web_host, web_port = os.getenv("WEBAPP_HOST", "127.0.0.1"), int(os.getenv("WEBAPP_PORT", "8000"))
    log.info("web app on http://%s:%s", "localhost" if web_host == "127.0.0.1" else web_host, web_port)
    try:
        extra = [] if web_host in ("127.0.0.1", "localhost", "0.0.0.0") else [web_host]
        panels = [u.strip() for u in os.getenv("GRAFANA_PANELS", "").split(",") if u.strip()]
        mapping = Path(os.getenv("MAPPING_FILE") or agent_mapping.LIVE_PATH)  # the file the agent watches
        uvicorn.run(make_app(hub, hosts=extra, grafana_panels=panels, mapping_path=mapping),
                    host=web_host, port=web_port,
                    log_level="warning")
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
