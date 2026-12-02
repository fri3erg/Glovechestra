# firmware

ESP-IDF v5.x project for the ESP32 DevKitC (WROOM-32), written in C with FreeRTOS tasks.

Planned layout (created from step 04 on):

- `main/`: `app_main`, task creation, Kconfig options
- `components/imu`: I2C driver for the two MPU-6050 (hand 0x68, forearm 0x69)
- `components/flex`: flex sensor ADC reads and calibration
- `components/contacts`: contact pad scanning, tap / double tap / slide
- `components/recognizer`: features, clutch and mode state machine
- `components/comm`: MQTT, CoAP and HTTP clients
- `components/haptics`: vibration motor patterns
- `components/model`: generated `model.h` (from `analysis/`)

Secrets go in `sdkconfig.defaults.local`; copy `sdkconfig.defaults.local.example` to start.
Tasks, topics and payloads are specified in `../SPEC.md` §5.
