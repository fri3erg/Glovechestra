# infra

`docker-compose.yml` with Mosquitto (1883), InfluxDB 2.x (8086, bucket `glovechestra`) and Grafana
(3000), plus `grafana/` provisioning for the datasource and dashboards. Built in step 02 (Matteo).

Note from testing the proxy (step 06): on a slow machine InfluxDB's automatic first-run setup
(`DOCKER_INFLUXDB_INIT_MODE=setup`) can fail with `503 Service Unavailable` and the container exits.
Starting InfluxDB without the init variables, waiting for `/health`, then calling
`POST /api/v2/setup` worked reliably.

Note from testing the agent (step 14): Mosquitto needs `set_tcp_nodelay true` in its config. Without
it, the gesture → ack round trip on localhost was 42 ms median (Nagle's algorithm holding small packets
until the delayed ACK); with it, 1 ms. Example config:

```
listener 1883
allow_anonymous true
set_tcp_nodelay true
```

Security (from the step 14 review): with `allow_anonymous true`, anything on the network can publish
`gc/<id>/event/gesture` and the desktop agent will press the mapped keys. The agent only obeys
`AGENT_DEVICES`, but a device id is easy to fake. For the real stack: `allow_anonymous false`, a
`password_file` with one user per client (each glove, agent, proxy, web app), and an `acl_file` so a
glove can only publish `gc/<its id>/#` and only the agent can publish `gc/+/ack`. The Python services
read `MQTT_USERNAME` / `MQTT_PASSWORD` from `.env`.

## Grafana panels in the web app (step 15)

The web app's Live page shows Grafana panels in iframes. Grafana refuses to be framed unless
`GF_SECURITY_ALLOW_EMBEDDING=true` is set on the container. The panel links (panel menu → Share →
Embed, the `/d-solo/...` URL) go in `.env` as `GRAFANA_PANELS`, comma separated. Viewers must be logged
in to Grafana in the same browser, or anonymous viewing must be enabled for that org.

