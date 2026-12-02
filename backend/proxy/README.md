# backend/proxy

Data proxy: HTTP on port 8080 and CoAP on UDP 5683 (`POST /samples`, `POST /metrics`), plus an MQTT
subscriber on `gc/#`. Writes to InfluxDB and logs protocol and payload size into `telemetry_stats`.
Built in step 06.
