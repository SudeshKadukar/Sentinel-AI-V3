# IoT integration
Use a private MQTT broker. Configure MQTT_HOST in backend. Subscribe to sentinel/advisory using an MQTT client (e.g. mosquitto_sub -h localhost -t sentinel/advisory). The JSON contains kind, timestamp, confidence and evidence filename. ESP32 can subscribe using an MQTT library; hardware firmware is not included. Do not use this topic for safety-critical control.
