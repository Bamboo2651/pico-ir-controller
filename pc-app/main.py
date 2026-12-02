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

from pico_connection import exchange, pico_ports

SIGNALS_FILE = Path(os.environ["LOCALAPPDATA"]) / "PicoIRController" / "signals.json"
BACKGROUND = "#eef2f7"
INK = "#17263b"
ACCENT = "#126a53"


def configure_styles(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=("Segoe UI", 10), foreground=INK, background=BACKGROUND)
    style.configure("TButton", padding=(12, 8))
    style.configure("Primary.TButton", background=ACCENT, foreground="white", bordercolor=ACCENT)
    style.map("Primary.TButton", background=[("disabled", "#d4dee5"), ("active", "#095743")],
              foreground=[("disabled", "#55667b")])
    style.configure("Header.TFrame", background="#172b42")
    style.configure("Header.TLabel", background="#172b42", foreground="white", font=("Segoe UI", 17, "bold"))
    style.configure("HeaderDetail.TLabel", background="#172b42", foreground="#d8e8f7")
    style.configure("Section.TLabel", font=("Segoe UI", 12, "bold"))
    style.configure("Muted.TLabel", foreground="#485e75")
    style.configure("Connected.TLabel", background="#172b42", foreground="#a8f0d4")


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
        self.renaming = None
        self.status = tk.StringVar(value="「＋ 新規登録」からリモコンのボタンを登録できます。")
        self.connection = tk.StringVar(value="Picoを確認中…")
        self.count = tk.StringVar()
        self.editor_label = tk.StringVar(value="信号の名前")

        configure_styles(root)
        root.title("Pico 赤外線リモコン")
        root.geometry("680x480")
        root.minsize(580, 425)
        root.protocol("WM_DELETE_WINDOW", root.withdraw)

        header = ttk.Frame(root, style="Header.TFrame", padding=(22, 16))
        header.pack(fill="x")
        ttk.Label(header, text="Pico 赤外線リモコン", style="Header.TLabel").pack(side="left")
        self.port_label = ttk.Label(header, textvariable=self.connection, style="HeaderDetail.TLabel")
        self.port_label.pack(side="right")

        panel = ttk.Frame(root, padding=(22, 15))
        panel.pack(fill="both", expand=True)
        heading = ttk.Frame(panel)
        heading.pack(fill="x", pady=(0, 9))
        ttk.Label(heading, text="登録済みの信号", style="Section.TLabel").pack(side="left")
        ttk.Label(heading, textvariable=self.count, style="Muted.TLabel").pack(side="left", padx=10)
        self.capture_button = ttk.Button(heading, text="＋ 新規登録", style="Primary.TButton", command=self.start_capture)
        self.capture_button.pack(side="right")

        list_frame = ttk.Frame(panel)
        list_frame.pack(fill="both", expand=True)
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)
        self.signal_list = tk.Listbox(
            list_frame, exportselection=False, activestyle="none", font=("Segoe UI", 12),
            background="white", foreground=INK, selectbackground="#d7ede7", selectforeground=INK,
            relief="flat", borderwidth=0, highlightthickness=1, highlightbackground="#c2cfdd",
            highlightcolor=ACCENT, height=7,
        )
        self.signal_list.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.signal_list.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.signal_list.configure(yscrollcommand=scrollbar.set)
        self.empty_label = tk.Label(list_frame, text="まだ信号がありません。", background="white", foreground="#485e75", font=("Segoe UI", 11))
        self.signal_list.bind("<<ListboxSelect>>", lambda _event: self.update_controls())
        self.signal_list.bind("<Double-Button-1>", self.send_clicked)
        self.signal_list.bind("<Return>", lambda _event: self.send_selected())
        root.bind("<Control-n>", lambda _event: self.start_capture())
        root.bind("<F2>", lambda _event: self.start_rename())

        buttons = ttk.Frame(panel)
        buttons.pack(fill="x", pady=12)
        self.send_button = ttk.Button(buttons, text="送信", style="Primary.TButton", command=self.send_selected)
        self.send_button.pack(side="left")
        self.rename_button = ttk.Button(buttons, text="名前を変更", command=self.start_rename)
        self.rename_button.pack(side="left", padx=(8, 0))
        self.delete_button = ttk.Button(buttons, text="削除", command=self.delete_selected)
        self.delete_button.pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="終了", command=self.quit).pack(side="right")
        self.status_label = ttk.Label(panel, textvariable=self.status, wraplength=520)
        self.status_label.pack(fill="x", anchor="w")
        panel.bind("<Configure>", lambda event: self.status_label.configure(wraplength=max(200, event.width - 44)))
        self.progress = ttk.Progressbar(panel, mode="indeterminate", length=120)

        self.name_panel = ttk.Frame(panel)
        ttk.Label(self.name_panel, textvariable=self.editor_label).pack(side="left")
        self.name_entry = ttk.Entry(self.name_panel)
        self.name_entry.pack(side="left", padx=8, fill="x", expand=True)
        self.name_entry.bind("<Return>", lambda _event: self.name_signal())
        ttk.Button(self.name_panel, text="保存", command=self.name_signal).pack(side="left")
        ttk.Button(self.name_panel, text="取消", command=self.cancel_naming).pack(side="left")

        self.tray = pystray.Icon("pico-ir-controller", tray_image(), "Pico 赤外線リモコン")
        self.refresh_signals()
        Thread(target=self.tray.run, daemon=True).start()
        root.after(75, self.process_actions)
        self.refresh_connection()

    def refresh_signals(self, selected_name=None):
        self.signal_list.delete(0, tk.END)
        for index, name in enumerate(self.signals):
            self.signal_list.insert(tk.END, name)
            if name == selected_name:
                self.signal_list.selection_set(index)
                self.signal_list.see(index)
        self.count.set(f"{len(self.signals)} 件")
        if self.signals:
            self.empty_label.place_forget()
        else:
            self.empty_label.place(in_=self.signal_list, relx=.5, rely=.5, anchor="center")
        self.update_controls()
        send_items = [
            pystray.MenuItem(name.replace("&", "&&"), self.tray_action("send", name))
            for name in self.signals
        ]
        self.tray.menu = pystray.Menu(
            pystray.MenuItem("リモコン画面を開く", self.tray_action("open"), default=True),
            pystray.Menu.SEPARATOR,
            *send_items,
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("終了", self.tray_action("quit")),
        )

    def refresh_connection(self):
        try:
            ports = pico_ports()
        except OSError:
            self.connection.set("USB接続を確認できません")
        else:
            if len(ports) == 1:
                self.connection.set(f"● Picoを検出  {ports[0]}")
            elif ports:
                self.connection.set("Picoは1台だけ接続してください")
            else:
                self.connection.set("Pico未接続")
            self.port_label.configure(style="Connected.TLabel" if len(ports) == 1 else "HeaderDetail.TLabel")
        self.root.after(1800, self.refresh_connection)

    def selected_name(self):
        selected = self.signal_list.curselection()
        return self.signal_list.get(selected[0]) if selected else None

    def is_busy(self):
        return self.pending is not None or self.closing or self.captured_pulses is not None or self.renaming is not None

    def update_controls(self):
        available = not self.is_busy()
        enabled = available and self.selected_name() is not None
        self.capture_button.state(["!disabled" if available else "disabled"])
        for button in (self.send_button, self.rename_button, self.delete_button):
            button.state(["!disabled" if enabled else "disabled"])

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
        self.start_operation(None, "リモコンを受信部に向け、ボタンを短く押してください（約8秒間受付）。")

    def send_clicked(self, event):
        if not self.signals:
            return
        index = self.signal_list.nearest(event.y)
        bounds = self.signal_list.bbox(index)
        if bounds is None:
            return
        _, row_top, _, row_height = bounds
        if row_top <= event.y < row_top + row_height:
            self.start_send(self.signal_list.get(index))

    def send_selected(self):
        name = self.selected_name()
        if name is not None:
            self.start_send(name)

    def start_send(self, name):
        if name in self.signals:
            self.start_operation(name, f"「{name}」を送信しています。")

    def start_operation(self, name, status):
        if self.is_busy():
            if self.root.state() == "withdrawn":
                self.tray.notify("別の操作が終わってから送信してください。")
            return
        self.status.set(status)
        self.progress.pack(fill="x", pady=(7, 0))
        self.progress.start()
        self.pending = (self.executor.submit(exchange, self.signals.get(name)), name)
        self.update_controls()

    def finish_operation(self):
        future, name = self.pending
        self.pending = None
        self.progress.stop()
        self.progress.pack_forget()
        try:
            response = future.result()
            if name is None:
                self.captured_pulses = response["pulses"]
                self.root.deiconify()
                self.root.lift()
                self.open_editor("信号の名前", "")
                self.status.set("信号を受信しました。名前を付けて保存してください。")
            else:
                self.status.set(f"「{name}」の赤外線信号を送信しました。")
        except (OSError, RuntimeError, ValueError) as error:
            self.status.set(str(error))
            if self.root.state() == "withdrawn":
                self.tray.notify(str(error))
        self.update_controls()

    def start_rename(self):
        name = self.selected_name()
        if not self.is_busy() and name is not None:
            self.renaming = name
            self.open_editor("新しい名前", name)
            self.status.set("新しい名前を入力して保存してください。")
            self.update_controls()

    def open_editor(self, label, name):
        self.editor_label.set(label)
        self.name_entry.delete(0, tk.END)
        self.name_entry.insert(0, name)
        self.name_entry.selection_range(0, tk.END)
        self.name_panel.pack(fill="x", before=self.status_label, pady=(0, 8))
        self.name_entry.focus_set()

    def name_signal(self):
        if self.captured_pulses is None and self.renaming is None:
            return
        name = self.name_entry.get().strip()
        if not name or (name in self.signals and name != self.renaming):
            self.status.set("空欄と登録済みの名前は使えません。")
            return
        if self.renaming is None:
            updated = {**self.signals, name: self.captured_pulses}
        else:
            updated = {name if key == self.renaming else key: pulses for key, pulses in self.signals.items()}
        if self.commit_signals(updated, name):
            self.clear_naming()
            self.status.set(f"「{name}」を保存しました。")

    def delete_selected(self):
        name = self.selected_name()
        if self.is_busy() or name is None:
            return
        if not messagebox.askokcancel("信号の削除", f"「{name}」を削除しますか？", parent=self.root):
            return
        updated = {key: pulses for key, pulses in self.signals.items() if key != name}
        if self.commit_signals(updated):
            self.status.set(f"「{name}」を削除しました。")

    def commit_signals(self, updated, selected_name=None):
        try:
            save_signals(updated)
        except OSError as error:
            self.status.set(f"保存できませんでした。{error}")
            return False
        self.signals = updated
        self.refresh_signals(selected_name)
        return True

    def cancel_naming(self):
        was_renaming = self.renaming is not None
        self.clear_naming()
        self.status.set("名前の変更を取り消しました。" if was_renaming else "登録を取り消しました。")

    def clear_naming(self):
        self.captured_pulses = None
        self.renaming = None
        self.name_panel.pack_forget()
        self.update_controls()

    def quit(self):
        if self.pending:
            self.closing = True
            self.status.set("現在の操作が終わり次第、終了します。")
            self.update_controls()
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
