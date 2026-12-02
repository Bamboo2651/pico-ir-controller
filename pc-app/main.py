import json
import msvcrt
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
import tkinter as tk
from tkinter import messagebox, ttk

import pystray
from PIL import Image, ImageDraw

from pico_connection import exchange

SIGNALS_FILE = Path(os.environ["LOCALAPPDATA"]) / "PicoIRController" / "signals.json"


def load_signals():
    try:
        return json.loads(SIGNALS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def save_signals(signals):
    SIGNALS_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary_file = SIGNALS_FILE.with_suffix(".tmp")
    temporary_file.write_text(json.dumps(signals, ensure_ascii=False), encoding="utf-8")
    temporary_file.replace(SIGNALS_FILE)


def tray_image():
    image = Image.new("RGBA", (64, 64))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((3, 3, 61, 61), radius=12, fill="#17233b")
    draw.rounded_rectangle((13, 25, 33, 44), radius=4, fill="#68dba6")
    draw.arc((25, 20, 49, 49), -65, 65, fill="#ffffff", width=3)
    draw.arc((20, 12, 57, 57), -57, 57, fill="#ffffff", width=3)
    return image


class RemoteApp:
    def __init__(self, root):
        self.root = root
        self.signals = load_signals()
        self.actions = SimpleQueue()
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.closing = False
        self.captured_pulses = None
        self.status = tk.StringVar(value="PicoをUSBで接続して登録を始めてください。")

        root.title("Pico 赤外線リモコン")
        root.geometry("480x365")
        root.minsize(390, 300)
        root.protocol("WM_DELETE_WINDOW", root.withdraw)

        panel = ttk.Frame(root, padding=20)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="登録したリモコン信号").pack(anchor="w", pady=(0, 8))
        self.signal_list = tk.Listbox(panel, exportselection=False, activestyle="none")
        self.signal_list.pack(fill="both", expand=True)
        self.signal_list.bind("<Double-Button-1>", lambda _event: self.send_selected())
        self.signal_list.bind("<Return>", lambda _event: self.send_selected())

        buttons = ttk.Frame(panel)
        buttons.pack(fill="x", pady=12)
        self.capture_button = ttk.Button(buttons, text="登録開始", command=self.start_capture)
        self.capture_button.pack(side="left")
        self.send_button = ttk.Button(buttons, text="選んだ信号を送信", command=self.send_selected)
        self.send_button.pack(side="left", padx=8)
        ttk.Button(buttons, text="終了", command=self.quit).pack(side="right")
        self.status_label = ttk.Label(panel, textvariable=self.status, wraplength=350)
        self.status_label.pack(anchor="w")

        self.name_panel = ttk.Frame(panel)
        ttk.Label(self.name_panel, text="信号の名前").pack(side="left")
        self.name_entry = ttk.Entry(self.name_panel)
        self.name_entry.pack(side="left", padx=8, fill="x", expand=True)
        self.name_entry.bind("<Return>", lambda _event: self.name_signal())
        ttk.Button(self.name_panel, text="保存", command=self.name_signal).pack(side="left")
        ttk.Button(self.name_panel, text="取消", command=self.cancel_naming).pack(side="left")

        self.tray = pystray.Icon("pico-ir-controller", tray_image(), "Pico 赤外線リモコン")
        self.refresh_signals()
        Thread(target=self.tray.run, daemon=True).start()
        root.after(75, self.process_actions)

    def refresh_signals(self):
        self.signal_list.delete(0, tk.END)
        for name in self.signals:
            self.signal_list.insert(tk.END, name)
        send_items = [
            pystray.MenuItem(name.replace("&", "&&"), self.tray_action("send", name))
            for name in self.signals
        ]
        self.tray.menu = pystray.Menu(
            pystray.MenuItem("登録画面を開く", self.tray_action("open"), default=True),
            pystray.Menu.SEPARATOR,
            *send_items,
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("終了", self.tray_action("quit")),
        )

    def tray_action(self, action, name=None):
        def enqueue(_icon, _item):
            self.actions.put((action, name))
        return enqueue

    def process_actions(self):
        try:
            while True:
                action, name = self.actions.get_nowait()
                if action == "quit" and self.quit():
                    return
                if action == "open":
                    self.root.deiconify()
                    self.root.lift()
                if action == "send":
                    self.start_send(name)
        except Empty:
            pass

        if self.pending and self.pending[0].done():
            if self.closing:
                self.pending = None
                self.quit()
                return
            self.finish_operation()
        self.root.after(75, self.process_actions)

    def start_capture(self):
        self.start_operation(None, "リモコンを受信部に向け、ボタンを短く押してください。")

    def send_selected(self):
        selected = self.signal_list.curselection()
        if not selected:
            self.status.set("送信する信号を一覧から選んでください。")
            return
        self.start_send(self.signal_list.get(selected[0]))

    def start_send(self, name):
        self.start_operation(name, f"「{name}」を送信しています。")

    def start_operation(self, name, status):
        if self.closing:
            return
        if self.pending or self.captured_pulses is not None:
            if self.root.state() == "withdrawn":
                self.tray.notify("別の操作が終わってから送信してください。")
            return
        self.status.set(status)
        self.capture_button.state(["disabled"])
        self.send_button.state(["disabled"])
        self.pending = (self.executor.submit(exchange, self.signals.get(name)), name)

    def finish_operation(self):
        future, name = self.pending
        self.pending = None
        self.capture_button.state(["!disabled"])
        self.send_button.state(["!disabled"])
        try:
            response = future.result()
            if name is None:
                self.captured_pulses = response["pulses"]
                self.root.deiconify()
                self.root.lift()
                self.capture_button.state(["disabled"])
                self.send_button.state(["disabled"])
                self.name_entry.delete(0, tk.END)
                self.name_panel.pack(fill="x", before=self.status_label, pady=(0, 8))
                self.name_entry.focus_set()
                self.status.set("信号を受信しました。名前を付けて保存してください。")
            else:
                self.status.set(f"「{name}」の赤外線信号を送信しました。")
        except (OSError, RuntimeError, ValueError) as error:
            self.status.set(str(error))
            if self.root.state() == "withdrawn":
                self.tray.notify(str(error))

    def name_signal(self):
        name = self.name_entry.get().strip()
        if not name or name in self.signals:
            self.status.set("空欄と登録済みの名前は使えません。")
            return
        updated = {**self.signals, name: self.captured_pulses}
        try:
            save_signals(updated)
        except OSError as error:
            self.status.set(f"保存できませんでした。{error}")
            return
        self.signals = updated
        self.refresh_signals()
        self.signal_list.selection_set(tk.END)
        self.clear_naming()
        self.status.set(f"「{name}」を保存しました。")

    def cancel_naming(self):
        self.clear_naming()
        self.status.set("登録をキャンセルしました。")

    def clear_naming(self):
        self.captured_pulses = None
        self.name_panel.pack_forget()
        self.capture_button.state(["!disabled"])
        self.send_button.state(["!disabled"])

    def quit(self):
        if self.pending:
            self.closing = True
            self.status.set("現在の操作が終わり次第、終了します。")
            return False
        self.tray.stop()
        self.executor.shutdown(wait=False)
        self.root.destroy()
        return True


def main():
    root = tk.Tk()
    root.withdraw()
    try:
        SIGNALS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with SIGNALS_FILE.with_name("app.lock").open("a+b") as lock:
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                messagebox.showinfo("Pico 赤外線リモコン", "すでに起動しています。通知領域のアイコンから登録画面を開けます。", parent=root)
                root.destroy()
                return
            RemoteApp(root)
            root.deiconify()
            root.mainloop()
    except (OSError, ValueError) as error:
        messagebox.showerror("Pico 赤外線リモコン", str(error), parent=root)
        root.destroy()


if __name__ == "__main__":
    main()
