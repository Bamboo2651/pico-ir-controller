import json
from array import array
from machine import Pin
from time import sleep_ms, ticks_add, ticks_diff, ticks_ms, ticks_us

MAX_PULSES = 1023
FRAME_GAP_US = 40000
CAPTURE_TIMEOUT_MS = 8000


def capture():
    receiver = Pin(16, Pin.IN, Pin.PULL_UP)
    read_level = receiver.value
    pulses = array("H", [0] * MAX_PULSES)
    deadline = ticks_add(ticks_ms(), CAPTURE_TIMEOUT_MS)
    level = read_level()
    while ticks_diff(deadline, ticks_ms()) > 0:
        next_level = read_level()
        if level == 1 and next_level == 0:
            break
        level = next_level
    else:
        return {"error": "timeout"}

    # VS1838B pulls OUT low when it receives a burst of infrared light.
    level = 0
    count = 0
    last_edge = ticks_us()
    while ticks_diff(deadline, ticks_ms()) > 0:
        next_level = read_level()
        now = ticks_us()
        elapsed = ticks_diff(now, last_edge)
        if elapsed >= FRAME_GAP_US:
            break
        if next_level != level:
            if count == MAX_PULSES:
                return {"error": "too_long"}
            pulses[count] = max(1, elapsed)
            count += 1
            level = next_level
            last_edge = now
    else:
        return {"error": "incomplete"}
    if count < 5 or count % 2 == 0:
        return {"error": "incomplete"}
    return {"pulses": list(pulses[:count])}


def send(pulses):
    from ir_tx import Player

    if (
        not 5 <= len(pulses) <= MAX_PULSES
        or len(pulses) % 2 == 0
        or any(not 1 <= pulse < FRAME_GAP_US for pulse in pulses)
    ):
        return {"error": "invalid"}

    sender = Player(Pin(15, Pin.OUT, value=0), freq=38000, asize=len(pulses) + 2)
    sender.play(pulses)
    while sender.busy():
        sleep_ms(1)
    return {"sent": True}


def respond(result):
    print("PICO_IR:" + json.dumps(result))
