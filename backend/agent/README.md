# backend/agent

Desktop agent: subscribes to `gc/+/event/gesture`, looks the gesture and mode up in `mapping.json`,
presses the shortcut with pynput (allow-list only), publishes `gc/<id>/ack` and writes `command_exec`.
Built in step 14.
