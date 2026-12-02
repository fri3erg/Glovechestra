# infra

`docker-compose.yml` with Mosquitto (1883), InfluxDB 2.x (8086, bucket `glovechestra`) and Grafana
(3000), plus `grafana/` provisioning for the datasource and dashboards. Built in step 02 (Matteo).

Note from testing the proxy (step 06): on a slow machine InfluxDB's automatic first-run setup
(`DOCKER_INFLUXDB_INIT_MODE=setup`) can fail with `503 Service Unavailable` and the container exits.
Starting InfluxDB without the init variables, waiting for `/health`, then calling
`POST /api/v2/setup` worked reliably.
