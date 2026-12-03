"""starts the desktop agent: gesture events over mqtt -> key presses on this pc.

run from the repo root:  python -m backend.agent [--dry-run]
settings come from .env (see .env.example). influx is optional: without INFLUXDB_TOKEN the agent
still presses keys and acks, it just doesn't log command_exec.
"""

import argparse
import logging
import os

import paho.mqtt.client as mqtt
from dotenv import load_dotenv

from backend.agent.agent import Agent, parse_devices
from backend.agent.keyboard import DryRunKeyboard, PynputKeyboard
from backend.agent.mapping import LIVE_PATH, MappingFile
from backend.common import contract as c
from backend.common.influx_sink import InfluxSink

log = logging.getLogger("agent")


def main() -> None:
    load_dotenv()  # first: MAPPING_FILE sets the default of --mapping
    p = argparse.ArgumentParser(description="turn glove gestures into key presses")
    p.add_argument("--dry-run", action="store_true", help="print the keys instead of pressing them")
    p.add_argument("--mapping", default=os.getenv("MAPPING_FILE") or str(LIVE_PATH),
                   help="mapping file (created from the default); the web app's map page edits it")
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

    sink = None
    if os.getenv("INFLUXDB_TOKEN"):
        sink = InfluxSink(os.environ["INFLUXDB_URL"], os.environ["INFLUXDB_TOKEN"],
                          os.environ["INFLUXDB_ORG"], os.environ["INFLUXDB_BUCKET"])
    else:
        log.warning("INFLUXDB_TOKEN not set: command_exec will not be logged")

    host, port = os.getenv("MQTT_HOST", "localhost"), int(os.getenv("MQTT_PORT", "1883"))
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="gc-agent")
    if os.getenv("MQTT_USERNAME"):  # needed once the broker turns off anonymous access
        client.username_pw_set(os.environ["MQTT_USERNAME"], os.getenv("MQTT_PASSWORD"))
    allowed = parse_devices(os.getenv("AGENT_DEVICES", os.getenv("DEVICE_ID", "")))
    if allowed is None:
        log.warning("AGENT_DEVICES and DEVICE_ID are empty: any device may press keys")
    agent = Agent(
        mapping=MappingFile(args.mapping),
        keyboard=DryRunKeyboard() if args.dry_run else PynputKeyboard(),
        publish=lambda topic, payload: client.publish(topic, payload, qos=c.MQTT_KINDS["ack"].qos),
        sink=sink,
        allowed_devices=allowed,
    )

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("mqtt connect failed: %s", reason_code)
            return
        # status too: a glove coming back online resets its duplicate filter
        client.subscribe([(c.subscription("event/gesture"), 1), (c.subscription("status"), 1)])
        log.info("listening on %s:%s for %s%s", host, port, ", ".join(sorted(allowed or {"any device"})),
                 " (dry run)" if args.dry_run else "")

    client.on_connect = on_connect
    client.on_message = lambda client, userdata, msg: agent.on_message(msg.topic, msg.payload)
    client.connect(host, port, keepalive=30)
    try:
        client.loop_forever()
    except KeyboardInterrupt:
        pass
    finally:
        client.disconnect()
        if sink is not None:
            sink.close()
        log.info("stopped; %d bad messages dropped", agent.rejected)


if __name__ == "__main__":
    main()
