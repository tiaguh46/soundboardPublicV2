"""Soundboard: plays your samples (mixed with your mic) into a virtual audio cable."""
import colorsys
import json
import queue
import re
import shutil
import sys
import tempfile
import threading
import urllib.parse
import urllib.request
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk
from tkinter import font as tkfont

import numpy as np
import sounddevice as sd
import soundfile as sf

try:
    from pynput import keyboard
except ImportError:
    keyboard = None

BASE = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
SAMPLES = BASE / "samples"
CONFIG = BASE / "config.json"
LOGO = BASE / "logo.gif"
ICON = BASE / "logo.ico"
RATE = 48000
BLOCK = 480  # 10 ms
COLUMNS = 5
PAD = 128  # size of one sound pad
TEXT_SIZE = 10  # default text size on a pad
NONE = "(none)"
AUDIO_TYPES = (".wav", ".mp3", ".ogg", ".flac")
MAX_DOWNLOAD = 50 * 1024 * 1024  # largest sound fetched from a link


def load_audio(path):
    """Load a file as float32 stereo at RATE."""
    data, rate = sf.read(str(path), dtype="float32", always_2d=True)
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    data = data[:, :2]
    if rate != RATE and len(data):
        length = int(len(data) * RATE / rate)
        old = np.linspace(0, 1, len(data), endpoint=False)
        new = np.linspace(0, 1, length, endpoint=False)
        data = np.column_stack([np.interp(new, old, data[:, c]) for c in (0, 1)])
    return data.astype("float32")


def sniff_type(head):
    """Guess the audio type from the first bytes of a file."""
    if head[:4] == b"RIFF":
        return ".wav"
    if head[:4] == b"OggS":
        return ".ogg"
    if head[:4] == b"fLaC":
        return ".flac"
    if head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        return ".mp3"
    return None


def download_sound(url):
    """Fetch an audio file from a link into a temp folder and return its path."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("Use a link that starts with http:// or https://")
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 Soundboard"})
    with urllib.request.urlopen(request, timeout=20) as reply:
        name = reply.headers.get_filename() or Path(urllib.parse.unquote(
            urllib.parse.urlsplit(reply.geturl()).path)).name
        data = reply.read(MAX_DOWNLOAD + 1)
    if len(data) > MAX_DOWNLOAD:
        raise ValueError("That file is larger than 50 MB.")
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "sound"
    kind = sniff_type(data[:4])
    if Path(name).suffix.lower() not in AUDIO_TYPES:
        if not kind:
            raise ValueError("That link opens a web page, not a sound.\n"
                             "Use a direct link to a WAV, MP3, OGG or FLAC file.")
        name += kind
    target = Path(tempfile.mkdtemp(prefix="soundboard_")) / name
    target.write_bytes(data)
    return target


class Voices:
    """The sounds currently playing on one output device."""

    def __init__(self):
        self.lock = threading.Lock()
        self.items = []  # [data, position, volume]

    def play(self, data, volume):
        with self.lock:
            self.items.append([data, 0, volume])

    def stop(self):
        with self.lock:
            self.items.clear()

    def mix(self, out, master):
        with self.lock:
            for item in self.items:
                data, pos, volume = item
                chunk = data[pos:pos + len(out)]
                out[:len(chunk)] += chunk * volume * master
                item[1] = pos + len(out)
            self.items = [i for i in self.items if i[1] < len(i[0])]


class Engine:
    def __init__(self):
        self.cable = Voices()
        self.monitor = Voices()
        self.streams = []
        self.active = []
        self.mic_buffer = np.zeros((0, 2), "float32")
        self.mic_lock = threading.Lock()
        self.mic_volume = 1.0
        self.sound_volume = 0.8
        self.monitor_volume = 0.5

    def _mic_in(self, data, frames, time, status):
        stereo = np.repeat(data[:, :1], 2, axis=1)
        with self.mic_lock:
            # keep at most 60 ms so the voice delay never builds up
            self.mic_buffer = np.concatenate([self.mic_buffer, stereo])[-BLOCK * 6:]

    def _cable_out(self, out, frames, time, status):
        out.fill(0)
        with self.mic_lock:
            voice = self.mic_buffer[:frames]
            self.mic_buffer = self.mic_buffer[frames:]
        out[:len(voice)] += voice * self.mic_volume
        self.cable.mix(out, self.sound_volume)
        np.clip(out, -1, 1, out=out)

    def _monitor_out(self, out, frames, time, status):
        out.fill(0)
        self.monitor.mix(out, self.monitor_volume)
        np.clip(out, -1, 1, out=out)

    def close(self):
        for stream in self.streams:
            stream.close()
        self.streams = []
        self.active = []
        self.cable.stop()
        self.monitor.stop()

    def open(self, mic, cable, headphones):
        """Each argument is a device index or None. Returns a list of errors."""
        self.close()
        errors = []
        plan = [
            ("Microphone", mic, sd.InputStream, 1, self._mic_in),
            ("Output to game/stream", cable, sd.OutputStream, 2, self._cable_out),
            ("Headphones", headphones, sd.OutputStream, 2, self._monitor_out),
        ]
        for label, device, kind, channels, callback in plan:
            if device is None:
                continue
            try:
                extra = None
                api = sd.query_hostapis(sd.query_devices(device)["hostapi"])["name"]
                if "WASAPI" in api:
                    extra = sd.WasapiSettings(auto_convert=True)
                stream = kind(device=device, samplerate=RATE, blocksize=BLOCK,
                              channels=channels, dtype="float32", latency="low",
                              callback=callback, extra_settings=extra)
                stream.start()
                self.streams.append(stream)
                if callback == self._cable_out:
                    self.active.append(self.cable)
                elif callback == self._monitor_out:
                    self.active.append(self.monitor)
            except Exception as exc:
                errors.append(f"{label}: {exc}")
        return errors


def list_devices(direction):
    """{name: index}. Prefers WASAPI on Windows (full names, low delay)."""
    apis = sd.query_hostapis()
    wasapi = [i for i, a in enumerate(apis) if "WASAPI" in a["name"]]
    result = {}
    for index, dev in enumerate(sd.query_devices()):
        if dev[f"max_{direction}_channels"] < 1:
            continue
        if wasapi and dev["hostapi"] != wasapi[0]:
            continue
        result[dev["name"]] = index
    return result


class Hotkeys:
    """Global hotkeys that also work while a game has focus."""
    MODS = {160: 17, 161: 17, 162: 17, 163: 17, 164: 18, 165: 18, 16: 16, 17: 17, 18: 18}

    def __init__(self, events):
        self.events = events
        self.held = set()
        if keyboard:
            self.listener = keyboard.Listener(on_press=self.press, on_release=self.release)
            self.listener.daemon = True
            self.listener.start()

    def code(self, key):
        vk = getattr(key, "vk", None)
        if vk is None:
            vk = getattr(getattr(key, "value", None), "vk", None)
        if vk in (160, 161):
            return 16
        return self.MODS.get(vk, vk)

    def press(self, key):
        vk = self.code(key)
        if vk is None or vk in self.held:  # ignore auto-repeat
            return
        self.held.add(vk)
        if vk not in (16, 17, 18):
            mods = sorted(self.held & {16, 17, 18})
            self.events.put("+".join(map(str, mods + [vk])))

    def release(self, key):
        self.held.discard(self.code(key))


def key_name(combo):
    names = {16: "Shift", 17: "Ctrl", 18: "Alt", 32: "Space", 106: "Num *",
             107: "Num +", 109: "Num -", 110: "Num .", 111: "Num /"}
    parts = []
    for vk in map(int, combo.split("+")):
        if vk in names:
            parts.append(names[vk])
        elif 48 <= vk <= 57 or 65 <= vk <= 90:
            parts.append(chr(vk))
        elif 96 <= vk <= 105:
            parts.append(f"Num {vk - 96}")
        elif 112 <= vk <= 135:
            parts.append(f"F{vk - 111}")
        else:
            parts.append(f"Key {vk}")
    return "+".join(parts)


def pad_color(index, value=0.95, saturation=0.72):
    """Rainbow colour for the pad at this position, like the keys in the logo."""
    r, g, b = colorsys.hsv_to_rgb((0.52 + index * 0.045) % 1, saturation, value)
    return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"


def blend(color, other, amount):
    """Mix two '#rrggbb' colours; amount 0 keeps the first, 1 gives the second."""
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in zip(a, b))


def rounded(canvas, x1, y1, x2, y2, r, **options):
    points = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
              x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(points, smooth=True, **options)


class App:
    BG, PANEL, CARD, LINE = "#0b0c10", "#14161d", "#222633", "#2c3140"
    TEXT, MUTED, INK = "#f4f5fa", "#8b90a3", "#07080c"
    ACCENT, DANGER = "#22d3ee", "#ff4d6d"
    FONT = "Segoe UI"

    def __init__(self, root):
        self.root = root
        self.engine = Engine()
        self.events = queue.Queue()
        self.downloads = queue.Queue()  # sounds fetched from links
        self.hotkeys = Hotkeys(self.events)
        self.cache = {}
        self.pads = {}
        self.waiting_for_key = None
        SAMPLES.mkdir(exist_ok=True)
        try:
            self.config = json.loads(CONFIG.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.config = {}
        self.sounds = self.config.setdefault("sounds", [])
        self.build_ui()
        self.start_audio()
        self.draw_buttons()
        self.poll_hotkeys()
        root.protocol("WM_DELETE_WINDOW", self.quit)

    def load_logo(self):
        """Every frame of logo.gif; an empty list if the file is missing."""
        frames = []
        try:
            while True:
                frames.append(tk.PhotoImage(file=str(LOGO), format=f"gif -index {len(frames)}"))
        except tk.TclError:
            pass
        return frames

    def animate_logo(self, index=0):
        self.logo.configure(image=self.frames[index])
        self.root.after(100, self.animate_logo, (index + 1) % len(self.frames))

    def set_icon(self):
        root = self.root
        if sys.platform == "win32":
            try:
                import ctypes
                # own taskbar icon instead of Python's, and a dark title bar
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Soundboard")
                root.update_idletasks()
                handle = ctypes.windll.user32.GetParent(root.winfo_id())
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    handle, 20, ctypes.byref(ctypes.c_int(1)), ctypes.sizeof(ctypes.c_int))
            except Exception:
                pass
        try:
            root.iconbitmap(default=str(ICON))
        except tk.TclError:
            if self.frames:
                root.iconphoto(True, self.frames[0])

    def build_ui(self):
        root = self.root
        root.title("Soundboard")
        root.geometry("720x780")
        root.minsize(690, 560)
        root.configure(bg=self.BG)
        self.frames = self.load_logo()
        self.set_icon()

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=self.BG)
        style.configure("Panel.TFrame", background=self.PANEL)
        style.configure("TLabel", background=self.BG, foreground=self.MUTED, font=(self.FONT, 10))
        style.configure("Panel.TLabel", background=self.PANEL)
        style.configure("TCombobox", fieldbackground=self.CARD, background=self.CARD,
                        foreground=self.TEXT, arrowcolor=self.ACCENT, bordercolor=self.LINE,
                        lightcolor=self.CARD, darkcolor=self.CARD, padding=5)
        style.map("TCombobox", fieldbackground=[("readonly", self.CARD)],
                  foreground=[("readonly", self.TEXT)], background=[("readonly", self.CARD)],
                  selectbackground=[("readonly", self.CARD)],
                  selectforeground=[("readonly", self.TEXT)],
                  bordercolor=[("focus", self.ACCENT)])
        style.configure("Horizontal.TScale", background=self.ACCENT, troughcolor=self.CARD,
                        bordercolor=self.PANEL, lightcolor=self.ACCENT, darkcolor=self.ACCENT)
        style.map("Horizontal.TScale", background=[("active", self.TEXT)])
        style.configure("Vertical.TScrollbar", background=self.CARD, troughcolor=self.BG,
                        bordercolor=self.BG, lightcolor=self.CARD, darkcolor=self.CARD,
                        arrowcolor=self.MUTED)
        style.map("Vertical.TScrollbar", background=[("active", self.LINE)])
        for option, value in (("background", self.CARD), ("foreground", self.TEXT),
                              ("selectBackground", self.ACCENT), ("selectForeground", self.INK)):
            root.option_add(f"*TCombobox*Listbox.{option}", value)

        header = tk.Frame(root, bg=self.BG)
        header.pack(fill="x", padx=14, pady=(14, 10))
        if self.frames:
            self.logo = tk.Label(header, bg=self.BG, bd=0)
            self.logo.pack(side="left", padx=(0, 14))
            self.animate_logo()
        titles = tk.Frame(header, bg=self.BG)
        titles.pack(side="left")
        tk.Label(titles, text="SOUNDBOARD", bg=self.BG, fg=self.TEXT,
                 font=(self.FONT, 22, "bold")).pack(anchor="w")
        tk.Label(titles, text="Left-click a pad to play it. Right-click for options.",
                 bg=self.BG, fg=self.MUTED, font=(self.FONT, 10)).pack(anchor="w")

        stripe = tk.Canvas(root, height=3, bg=self.BG, highlightthickness=0)
        stripe.pack(fill="x")
        stripe.bind("<Configure>", self.draw_stripe)

        panel = ttk.Frame(root, padding=14, style="Panel.TFrame")
        panel.pack(fill="x", padx=14, pady=12)
        panel.columnconfigure(1, weight=1)

        self.combos = {}
        rows = [("mic", "Your microphone", "input"),
                ("cable", "Send to (CABLE Input)", "output"),
                ("headphones", "Your headphones", "output")]
        for row, (key, label, direction) in enumerate(rows):
            ttk.Label(panel, text=label, style="Panel.TLabel").grid(row=row, column=0, sticky="w", pady=3)
            devices = list_devices(direction)
            combo = ttk.Combobox(panel, state="readonly", values=[NONE, *devices])
            saved = self.config.get(key)
            if saved is None:
                default = sd.default.device[0 if direction == "input" else 1]
                if key == "cable":
                    saved = next((n for n in devices if "CABLE Input" in n), NONE)
                else:
                    info = sd.query_devices(default)["name"] if default >= 0 else ""
                    saved = next((n for n in devices if info and "CABLE" not in n and n.startswith(info)), NONE)
            combo.set(saved if saved in devices else NONE)
            combo.grid(row=row, column=1, sticky="ew", padx=(12, 0), pady=3)
            combo.bind("<<ComboboxSelected>>", lambda e: self.start_audio())
            self.combos[key] = (combo, devices)

        sliders = [("mic_volume", "Mic volume"), ("sound_volume", "Sounds (others hear)"),
                   ("monitor_volume", "Sounds (you hear)")]
        for row, (key, label) in enumerate(sliders, start=3):
            ttk.Label(panel, text=label, style="Panel.TLabel").grid(row=row, column=0, sticky="w")
            value = self.config.get(key, getattr(self.engine, key))
            setattr(self.engine, key, value)
            scale = ttk.Scale(panel, from_=0, to=1.5, value=value,
                              command=lambda v, k=key: setattr(self.engine, k, float(v)))
            scale.grid(row=row, column=1, sticky="ew", padx=(12, 0), pady=4)

        bar = ttk.Frame(root, padding=(14, 0))
        bar.pack(fill="x")
        self.button(bar, "+  Add samples", self.add_samples, self.ACCENT, self.INK).pack(side="left")
        self.button(bar, "+  Add from link", self.add_from_link, self.CARD, self.TEXT).pack(side="left", padx=(8, 0))
        self.button(bar, "Stop all", self.stop_all, self.CARD, self.TEXT, self.DANGER).pack(side="left", padx=8)
        self.status = ttk.Label(bar, text="")
        self.status.pack(side="left", padx=4)

        area = ttk.Frame(root, padding=(10, 10, 14, 14))
        area.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(area, bg=self.BG, highlightthickness=0)
        scroll = ttk.Scrollbar(area, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.grid = ttk.Frame(self.canvas)
        self.canvas.create_window(0, 0, window=self.grid, anchor="nw")
        self.grid.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        root.bind_all("<MouseWheel>", lambda e: self.canvas.yview_scroll(-e.delta // 120, "units"))

    def draw_stripe(self, event):
        stripe = event.widget
        stripe.delete("all")
        steps = 60
        for i in range(steps):
            stripe.create_rectangle(event.width * i / steps, 0, event.width * (i + 1) / steps + 1, 3,
                                    fill=pad_color(i * 22 / steps), width=0)

    def button(self, parent, text, command, bg, fg, hover=None):
        return tk.Button(parent, text=text, command=command, bg=bg, fg=fg,
                         activebackground=hover or self.TEXT, activeforeground=self.INK,
                         relief="flat", bd=0, highlightthickness=0, padx=16, pady=8, cursor="hand2",
                         font=(self.FONT, 10, "bold"))

    def draw_buttons(self):
        for child in self.grid.winfo_children():
            child.destroy()
        self.pads = {}
        for i, sound in enumerate(self.sounds):
            pad = tk.Canvas(self.grid, width=PAD, height=PAD, bg=self.BG, cursor="hand2",
                            takefocus=1, highlightthickness=2,
                            highlightbackground=self.BG, highlightcolor=self.TEXT)
            pad.grid(row=i // COLUMNS, column=i % COLUMNS, padx=2, pady=2)
            face, color, bright = self.paint_pad(pad, i, sound)
            self.pads[id(sound)] = (pad, face, color)
            pad.bind("<Enter>", lambda e, p=pad, f=face, c=bright: p.itemconfigure(f, fill=c))
            pad.bind("<Leave>", lambda e, p=pad, f=face, c=color: p.itemconfigure(f, fill=c))
            pad.bind("<Button-1>", lambda e, s=sound: self.play(s))
            pad.bind("<Return>", lambda e, s=sound: self.play(s))
            pad.bind("<space>", lambda e, s=sound: self.play(s))
            pad.bind("<Button-3>", lambda e, s=sound: self.menu(e, s))
        if not self.sounds:
            ttk.Label(self.grid, text="No samples yet. Click '+ Add samples'.",
                      padding=(6, 20)).grid()

    def paint_pad(self, pad, index, sound):
        """Draw one pad; uses the sound's own colours and font when it has them."""
        color = sound.get("color")
        if color:
            glow, bright = blend(color, "#000000", 0.66), blend(color, "#ffffff", 0.4)
        else:
            color, glow, bright = pad_color(index), pad_color(index, 0.32, 0.85), pad_color(index, 1.0, 0.45)
        ink = sound.get("text_color") or self.INK
        family, size = sound.get("font") or self.FONT, sound.get("size") or TEXT_SIZE
        rounded(pad, 3, 3, PAD - 3, PAD - 3, 26, fill=glow)
        face = rounded(pad, 9, 9, PAD - 9, PAD - 9, 20, fill=color)
        hotkey = sound.get("hotkey")
        pad.create_text(PAD / 2, PAD / 2 - (8 if hotkey else 0), text=sound["name"][:40],
                        width=PAD - 34, justify="center", fill=ink, font=(family, size, "bold"))
        if hotkey:
            pad.create_text(PAD / 2, PAD - 24, text=key_name(hotkey), fill=ink,
                            font=(family, max(7, min(size - 2, 10))))
        return face, color, bright

    def flash(self, sound):
        """Light a pad up for a moment when its sound starts."""
        pad, face, color = self.pads.get(id(sound), (None, None, None))
        if pad is None or not pad.winfo_exists():
            return
        pad.itemconfigure(face, fill="#ffffff")
        pad.after(140, lambda: pad.winfo_exists() and pad.itemconfigure(face, fill=color))

    def menu(self, event, sound):
        menu = tk.Menu(self.root, tearoff=0, bg=self.CARD, fg=self.TEXT, bd=0,
                       activebackground=self.ACCENT, activeforeground=self.INK)
        menu.add_command(label="Customise...", command=lambda: self.customise(sound))
        menu.add_separator()
        menu.add_command(label="Rename", command=lambda: self.rename(sound))
        menu.add_command(label="Set hotkey", command=lambda: self.ask_hotkey(sound))
        menu.add_command(label="Clear hotkey", command=lambda: self.set_hotkey(sound, None))
        menu.add_command(label="Volume...", command=lambda: self.volume(sound))
        menu.add_separator()
        menu.add_command(label="Remove", command=lambda: self.remove(sound))
        menu.tk_popup(event.x_root, event.y_root)

    def add_samples(self):
        paths = filedialog.askopenfilenames(
            title="Choose samples",
            filetypes=[("Audio", "*.wav *.mp3 *.ogg *.flac"), ("All files", "*.*")])
        for source in map(Path, paths):
            try:
                self.add_file(source)
            except Exception as exc:
                messagebox.showerror("Could not add file", f"{source.name}\n{exc}")
        self.save()
        self.draw_buttons()

    def add_file(self, source):
        load_audio(source)  # reject files we cannot play
        SAMPLES.mkdir(exist_ok=True)
        target = SAMPLES / source.name
        number = 2
        while target.exists():
            target = SAMPLES / f"{source.stem}_{number}{source.suffix}"
            number += 1
        shutil.copy2(source, target)
        self.sounds.append({"name": source.stem, "file": target.name,
                            "volume": 1.0, "hotkey": None})

    def add_from_link(self):
        url = simpledialog.askstring(
            "Add from link", "Paste a direct link to a WAV, MP3, OGG or FLAC file:",
            parent=self.root)
        if not url or not url.strip():
            return
        self.status.configure(text="Downloading...")
        self.fetch(url, lambda source, error: self.finish_download(url, source, error))

    def fetch(self, url, done):
        """Download a link in the background, then call done(path, error) in the window."""
        def work():
            try:
                self.downloads.put((done, download_sound(url), None))
            except Exception as exc:
                self.downloads.put((done, None, exc))
        threading.Thread(target=work, daemon=True).start()

    def finish_download(self, url, source, error):
        self.status.configure(text="")
        try:
            if error:
                raise error
            self.add_file(source)
            self.sounds[-1]["url"] = url.strip()
            self.save()
            self.draw_buttons()
            self.status.configure(text=f"Added '{self.sounds[-1]['name']}'")
        except Exception as exc:
            messagebox.showerror("Could not add from link", f"{url.strip()}\n\n{exc}")
        finally:
            if source:
                shutil.rmtree(source.parent, ignore_errors=True)

    def play(self, sound):
        try:
            name = sound["file"]
            if name not in self.cache:
                self.cache[name] = load_audio(SAMPLES / name)
        except Exception as exc:
            self.status.configure(text=f"Cannot play {sound['name']}: {exc}")
            return
        # only queue on devices that are open, otherwise sounds pile up
        for voices in self.engine.active:
            voices.play(self.cache[name], sound.get("volume", 1.0))
        self.flash(sound)

    def stop_all(self):
        self.engine.cable.stop()
        self.engine.monitor.stop()

    def rename(self, sound):
        name = simpledialog.askstring("Rename", "New name:", initialvalue=sound["name"])
        if name:
            sound["name"] = name
            self.save()
            self.draw_buttons()

    def volume(self, sound):
        value = simpledialog.askinteger("Volume", "Volume for this sample (0-200%):",
                                        initialvalue=round(sound.get("volume", 1) * 100),
                                        minvalue=0, maxvalue=200)
        if value is not None:
            sound["volume"] = value / 100
            self.save()

    def remove(self, sound):
        if messagebox.askyesno("Remove", f"Remove '{sound['name']}'?"):
            self.sounds.remove(sound)
            self.cache.pop(sound["file"], None)
            (SAMPLES / sound["file"]).unlink(missing_ok=True)  # deletes our copy only
            self.save()
            self.draw_buttons()

    def customise(self, sound):
        """Window to change one button's name, colours, font, text size, hotkey and sound."""
        index = self.sounds.index(sound)
        draft = {key: sound.get(key) for key in ("name", "color", "text_color", "font", "size", "hotkey")}
        win = tk.Toplevel(self.root, bg=self.BG, padx=18, pady=16)
        win.title("Customise button")
        win.transient(self.root)
        win.resizable(False, False)
        win.geometry(f"+{self.root.winfo_rootx() + 60}+{self.root.winfo_rooty() + 60}")

        preview = tk.Canvas(win, width=PAD, height=PAD, bg=self.BG, highlightthickness=0)
        preview.grid(row=0, column=0, columnspan=3, pady=(0, 14))
        name = tk.StringVar(value=sound["name"])
        family = tk.StringVar(value=draft["font"] or self.FONT)
        size = tk.StringVar(value=str(draft["size"] or TEXT_SIZE))
        link = tk.StringVar(value=sound.get("url", ""))
        loaded = {"url": sound.get("url", ""), "file": None, "busy": False}

        def refresh(*_):
            draft["name"] = name.get().strip() or sound["name"]
            draft["font"] = family.get() if family.get() != self.FONT else None
            try:
                number = max(6, min(28, int(size.get())))
                draft["size"] = number if number != TEXT_SIZE else None
            except ValueError:
                pass  # half-typed number: keep the last good size
            preview.delete("all")
            self.paint_pad(preview, index, draft)
            swatches["color"].configure(bg=draft["color"] or pad_color(index))
            swatches["text_color"].configure(bg=draft["text_color"] or self.INK)
            key_label.configure(text=key_name(draft["hotkey"]) if draft["hotkey"] else "None")

        def label(row, text):
            tk.Label(win, text=text, bg=self.BG, fg=self.MUTED, font=(self.FONT, 10)).grid(
                row=row, column=0, sticky="w", padx=(0, 14), pady=5)

        def small(text, command, parent=None):
            return tk.Button(parent or win, text=text, command=command, bg=self.CARD, fg=self.TEXT,
                             activebackground=self.LINE, activeforeground=self.TEXT, relief="flat",
                             bd=0, highlightthickness=0, padx=10, pady=4, cursor="hand2",
                             font=(self.FONT, 9))

        def pick(key, title):
            chosen = colorchooser.askcolor(color=swatches[key].cget("bg"), title=title, parent=win)[1]
            if chosen:
                draft[key] = chosen.lower()
                refresh()

        def default(key):
            draft[key] = None
            refresh()

        label(1, "Name")
        tk.Entry(win, textvariable=name, bg=self.CARD, fg=self.TEXT, insertbackground=self.TEXT,
                 relief="flat", font=(self.FONT, 10), width=26).grid(
                     row=1, column=1, columnspan=2, sticky="ew", ipady=4)

        swatches = {}
        for row, key, text in ((2, "color", "Button colour"), (3, "text_color", "Text colour")):
            label(row, text)
            swatches[key] = tk.Button(win, width=10, relief="flat", bd=0, cursor="hand2",
                                      highlightthickness=1, highlightbackground=self.LINE,
                                      command=lambda k=key, t=text: pick(k, t))
            swatches[key].grid(row=row, column=1, sticky="ew", ipady=3)
            small("Default", lambda k=key: default(k)).grid(row=row, column=2, padx=(8, 0))

        label(4, "Font")
        fonts = sorted({f for f in tkfont.families(win) if not f.startswith("@")} | {self.FONT})
        ttk.Combobox(win, textvariable=family, values=fonts, state="readonly").grid(
            row=4, column=1, columnspan=2, sticky="ew")

        label(5, "Text size")
        tk.Spinbox(win, from_=6, to=28, textvariable=size, width=5, bg=self.CARD, fg=self.TEXT,
                   buttonbackground=self.CARD, insertbackground=self.TEXT, relief="flat",
                   font=(self.FONT, 10)).grid(row=5, column=1, sticky="w", ipady=3)

        def change_key():
            if not keyboard:
                messagebox.showwarning("Hotkeys", "Install pynput to use hotkeys.", parent=win)
                return
            key_label.configure(text="Press a key... (Esc cancels)")
            self.waiting_for_key = got_key

        def got_key(combo):
            if combo:
                draft["hotkey"] = combo
            if win.winfo_exists():
                refresh()

        def clear_key():
            self.waiting_for_key = None
            default("hotkey")

        label(6, "Hotkey")
        key_label = tk.Label(win, bg=self.BG, fg=self.TEXT, font=(self.FONT, 10, "bold"), anchor="w")
        key_label.grid(row=6, column=1, columnspan=2, sticky="w")
        keys = tk.Frame(win, bg=self.BG)
        keys.grid(row=7, column=1, columnspan=2, sticky="w")
        for text, command in (("Change", change_key), ("Clear", clear_key)):
            small(text, command, keys).pack(side="left", padx=(0, 8))

        def drop_download():
            if loaded["file"]:
                shutil.rmtree(loaded["file"].parent, ignore_errors=True)
                loaded["file"] = None

        def load_link(then=None):
            url = link.get().strip()
            if not url or loaded["busy"]:
                return
            loaded["busy"] = True
            link_note.configure(text="Downloading...", fg=self.MUTED)

            def done(source, error):
                loaded["busy"] = False
                try:
                    if error:
                        raise error
                    load_audio(source)  # reject files we cannot play
                except Exception as exc:
                    if source:
                        shutil.rmtree(source.parent, ignore_errors=True)
                    if win.winfo_exists():
                        link_note.configure(text=f"Could not load: {exc}", fg=self.DANGER)
                    return
                if not win.winfo_exists():
                    shutil.rmtree(source.parent, ignore_errors=True)
                    return
                drop_download()
                loaded["url"], loaded["file"] = url, source
                link_note.configure(text=f"Loaded {source.name}. Save to use it.", fg=self.ACCENT)
                if then:
                    then()
            self.fetch(url, done)

        label(8, "Sound link")
        tk.Entry(win, textvariable=link, bg=self.CARD, fg=self.TEXT, insertbackground=self.TEXT,
                 relief="flat", font=(self.FONT, 10), width=26).grid(
                     row=8, column=1, sticky="ew", ipady=4, pady=(8, 0))
        small("Load", load_link).grid(row=8, column=2, padx=(8, 0), pady=(8, 0))
        link_note = tk.Label(win, bg=self.BG, fg=self.MUTED, font=(self.FONT, 9), anchor="w",
                             justify="left", wraplength=300,
                             text="Paste a direct link to a WAV, MP3, OGG or FLAC file.")
        link_note.grid(row=9, column=1, columnspan=2, sticky="w", pady=(4, 0))

        def close():
            self.waiting_for_key = None
            drop_download()
            win.destroy()

        def apply():
            if loaded["busy"]:
                return
            if link.get().strip() and link.get().strip() != loaded["url"]:
                load_link(apply)  # fetch the pasted link first, then save
                return
            refresh()
            if loaded["file"]:
                old = sound["file"]
                self.add_file(loaded["file"])  # copies it into the samples folder
                added = self.sounds.pop()
                sound["file"], sound["url"] = added["file"], loaded["url"]
                if not any(other["file"] == old for other in self.sounds):
                    self.cache.pop(old, None)
                    try:
                        (SAMPLES / old).unlink()
                    except OSError:
                        pass
            elif not link.get().strip():
                sound.pop("url", None)
            sound["name"] = draft["name"]
            for key in ("color", "text_color", "font", "size"):
                if draft[key] is None:
                    sound.pop(key, None)
                else:
                    sound[key] = draft[key]
            close()
            self.set_hotkey(sound, draft["hotkey"])  # also saves and redraws the pads

        actions = tk.Frame(win, bg=self.BG)
        actions.grid(row=10, column=0, columnspan=3, sticky="e", pady=(18, 0))
        self.button(actions, "Cancel", close, self.CARD, self.TEXT).pack(side="right")
        self.button(actions, "Save", apply, self.ACCENT, self.INK).pack(side="right", padx=8)

        for variable in (name, family, size):
            variable.trace_add("write", refresh)
        refresh()
        win.protocol("WM_DELETE_WINDOW", close)
        win.bind("<Return>", lambda e: apply())
        win.grab_set()

    def ask_hotkey(self, sound):
        if not keyboard:
            messagebox.showwarning("Hotkeys", "Install pynput to use hotkeys.")
            return
        self.waiting_for_key = lambda combo: combo and self.set_hotkey(sound, combo)
        self.status.configure(text=f"Press a key for '{sound['name']}' (Esc cancels)")

    def set_hotkey(self, sound, combo):
        for other in self.sounds:
            if combo and other.get("hotkey") == combo:
                other["hotkey"] = None
        sound["hotkey"] = combo
        self.save()
        self.draw_buttons()

    def poll_hotkeys(self):
        while not self.downloads.empty():
            done, source, error = self.downloads.get()
            done(source, error)
        while not self.events.empty():
            combo = self.events.get()
            if self.waiting_for_key:
                got_key, self.waiting_for_key = self.waiting_for_key, None
                self.status.configure(text="")
                got_key(None if combo == "27" else combo)  # Esc cancels
                continue
            for sound in self.sounds:
                if sound.get("hotkey") == combo:
                    self.play(sound)
        self.root.after(15, self.poll_hotkeys)

    def start_audio(self):
        chosen = {}
        for key, (combo, devices) in self.combos.items():
            self.config[key] = combo.get()
            chosen[key] = devices.get(combo.get())
        errors = self.engine.open(chosen["mic"], chosen["cable"], chosen["headphones"])
        if errors:
            messagebox.showerror("Audio device problem", "\n\n".join(errors))
        self.status.configure(text="" if chosen["cable"] is not None
                              else "Pick 'CABLE Input' so others can hear you")
        self.save()

    def save(self):
        for key in ("mic_volume", "sound_volume", "monitor_volume"):
            self.config[key] = getattr(self.engine, key)
        CONFIG.write_text(json.dumps(self.config, indent=2), encoding="utf-8")

    def quit(self):
        self.save()
        self.engine.close()
        self.root.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    App(window)
    window.mainloop()
