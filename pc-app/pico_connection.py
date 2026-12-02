import json
import subprocess
import sys
from pathlib import Path

from serial.tools import list_ports

FIRMWARE = Path(__file__).resolve().parents[1] / "pico" / "remote.py"
ERRORS = {
    "timeout": "信号を受信できませんでした。受信部にリモコンを向けて、ボタンを短く押してください。",
    "too_long": "信号が長すぎます。ボタンを短く押してもう一度試してください。",
    "incomplete": "短すぎるか途中で切れた信号でした。もう一度登録を開始してください。",
    "invalid": "保存された信号の形式を確認できませんでした。",
}


def pico_ports():
    return [port.device for port in list_ports.comports() if port.vid == 0x2E8A and port.pid == 0x0005]


def exchange(pulses=None):
    ports = pico_ports()
    if len(ports) != 1:
        raise RuntimeError("MicroPythonを起動したPicoをUSBで1台接続してください。")

    operation = "capture()" if pulses is None else f"send({json.dumps(pulses)})"
    firmware = FIRMWARE.read_text(encoding="utf-8")
    executable = Path(sys.executable)
    if executable.name.lower() == "pythonw.exe":
        executable = executable.with_name("python.exe")
    command = [str(executable), "-m", "mpremote", "connect", ports[0], "exec",
               f"{firmware}\nrespond({operation})\n", "disconnect"]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=20, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Picoの応答が途切れました。USB接続を確認してください。") from error

    output = result.stdout + result.stderr
    if "failed to access" in output or "PermissionError" in output:
        raise RuntimeError(f"{ports[0]} が使用中です。VS CodeのMicroPicoを切断してください。")
    if "ImportError" in output and "ir_tx" in output:
        raise RuntimeError("Picoに送信用の ir_tx ライブラリが必要です。READMEのセットアップを確認してください。")
    for line in result.stdout.splitlines():
        if line.startswith("PICO_IR:"):
            response = json.loads(line.removeprefix("PICO_IR:"))
            if "error" in response:
                raise RuntimeError(ERRORS[response["error"]])
            return response
    raise RuntimeError(output.strip() or "Picoの応答がありませんでした。")
