"""Shared sample generator and ESP32 GPIO output for both lab protocols."""
from machine import Pin


def reading(sequence):
    phase = sequence % 32
    step = min(phase, 32 - phase)
    return {"seq": sequence, "value": round(20 + step * 0.875, 3)}


def run(mode, host=None, student_id=None, port=1883):
    gpio = Pin(2, Pin.OUT, value=0)

    def led(on):
        gpio.value(on)
        print("GPIO2", "on" if on else "off", "level", gpio.value())

    try:
        if mode == "coap":
            from coap_board import CoapBoard
            CoapBoard(reading, led).run()
        elif mode == "mqtt":
            from mqtt_board import MqttBoard
            MqttBoard(reading, led, host, student_id, port).run()
    except KeyboardInterrupt:
        print("Lab stopped")
    finally:
        gpio.value(0)
