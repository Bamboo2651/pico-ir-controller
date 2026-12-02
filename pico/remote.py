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


def decode_daikin2_section(pulses, start, size):
    if not 3100 <= pulses[start] <= 3900 or not 1400 <= pulses[start + 1] <= 2100:
        return None

    data = bytearray(size)
    for bit in range(size * 8):
        offset = start + 2 + bit * 2
        mark, space = pulses[offset], pulses[offset + 1]
        if not 250 <= mark <= 700:
            return None
        if 950 <= space <= 1650:
            data[bit // 8] |= 1 << (bit % 8)
        elif not 250 <= space <= 700:
            return None

    if data[:3] == b"\x11\xda\x27" and (sum(data[:-1]) & 255) == data[-1]:
        return data
    return None


def daikin2_waveform(pulses):
    # DAIKIN2: 20-byte and 19-byte sections, each with a header and a final mark.
    second_start = len(pulses) - (19 * 16 + 3)
    first_start = second_start - (20 * 16 + 4)
    if (
        first_start < 2
        or first_start % 2
        or not 22000 <= pulses[first_start - 1] <= 28000
        or not 31000 <= pulses[second_start - 1] <= 39000
    ):
        return None

    first = decode_daikin2_section(pulses, first_start, 20)
    second = decode_daikin2_section(pulses, second_start, 19)
    if first is None or second is None:
        return None

    # A demodulating receiver may fragment the long leader mark. Rebuild the
    # entire waveform only when both sections match the signature and checksum.
    waveform = [10024, 25180]
    for index, section in enumerate((first, second)):
        waveform.extend((3500, 1728))
        for byte in section:
            for bit in range(8):
                waveform.extend((460, 1270 if byte & (1 << bit) else 420))
        waveform.append(460)
        if index == 0:
            waveform.append(35204)
    return waveform


def send(pulses):
    if (
        not 5 <= len(pulses) <= MAX_PULSES
        or len(pulses) % 2 == 0
        or any(not 1 <= pulse < FRAME_GAP_US for pulse in pulses)
    ):
        return {"error": "invalid"}

    from ir_tx import IR, Player

    pin = Pin(15, Pin.OUT, value=0)
    corrected = daikin2_waveform(pulses)
    if corrected is None:
        sender = Player(pin, asize=len(pulses) + 2)
    else:
        class Daikin2Player(Player):
            def __init__(self, pin, size):
                IR.__init__(self, pin, 36700, size, 50, False)

        pulses = corrected
        sender = Daikin2Player(pin, len(pulses) + 2)

    sender.play(pulses)
    while sender.busy():
        sleep_ms(1)
    return {"sent": True}


def respond(result):
    print("PICO_IR:" + json.dumps(result))
