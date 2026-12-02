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
