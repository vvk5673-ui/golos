"""
Voice Input v3 — Vosk streaming + voice commands
Alt+X = start / stop

Voice commands (say while recording):
  удали          — delete last word
  удали все      — delete everything typed this session
  точка          — .
  запятая        — ,
  вопрос         — ?
  восклицание    — !
  новая строка   — Enter
  двоеточие      — :
  тире           — —
  абзац          — double Enter
"""

import os, queue, threading, time, json, re, winsound
import sounddevice as sd
import vosk
import keyboard, pyperclip
from PIL import Image, ImageDraw
import pystray

# ── settings ───────────────────────────────────────────────
HOTKEY      = "alt+x"
MODEL_PATH  = r"C:\Users\PC\golos\model"
SAMPLE_RATE = 16000
BLOCK_SIZE  = 4000
# ───────────────────────────────────────────────────────────

PUNCT = {
    "точка":           ".",
    "запятая":         ",",
    "вопрос":          "?",
    "вопросительный":  "?",
    "восклицание":     "!",
    "восклицательный": "!",
    "двоеточие":       ":",
    "точка с запятой": ";",
    "тире":            " — ",
    "новая строка":    "\n",
    "с новой строки":  "\n",
    "абзац":           "\n\n",
}

DELETE_CMDS     = {"удали", "удалить", "удали слово", "стереть", "стери", "удали это"}
DELETE_ALL_CMDS = {"удали все", "удалить все", "стереть все", "удали всё", "удалить всё", "стереть всё"}


def make_tray_icon(active: bool) -> Image.Image:
    """Draw a clean mic icon: blue circle + white microphone (Mac-style)."""
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # background circle
    bg = "#007AFF" if active else "#8E8E93"   # blue when active, gray when idle
    d.ellipse([0, 0, size - 1, size - 1], fill=bg)

    # mic capsule (rounded rectangle) — upper center
    mx, my = size // 2, size // 2
    cw, ch = 72, 96          # capsule width / height
    cx0, cy0 = mx - cw // 2, my - ch // 2 - 16
    cx1, cy1 = mx + cw // 2, my + ch // 2 - 16
    r = cw // 2
    d.rounded_rectangle([cx0, cy0, cx1, cy1], radius=r, fill="white")

    # mic stand arc
    arc_margin = 44
    arc_top    = my - 10
    arc_bot    = my + 52
    d.arc([arc_margin, arc_top, size - arc_margin, arc_bot],
          start=180, end=0, fill="white", width=12)

    # vertical stem
    d.rectangle([mx - 6, my + 44, mx + 6, my + 68], fill="white")

    # horizontal base
    d.rectangle([mx - 34, my + 64, mx + 34, my + 76], fill="white")

    return img.resize((64, 64), Image.LANCZOS)


ICON_IDLE = make_tray_icon(active=False)   # gray
ICON_REC  = make_tray_icon(active=True)    # blue


def type_text(text: str) -> int:
    if not text:
        return 0
    pyperclip.copy(text)
    keyboard.press_and_release("ctrl+v")
    time.sleep(0.08)
    return len(text)


def process_text(text: str, chars_typed: list) -> bool:
    t = text.strip()
    low = t.lower()

    if low in DELETE_ALL_CMDS:
        if chars_typed[0] > 0:
            for _ in range(chars_typed[0]):
                keyboard.press_and_release("backspace")
            chars_typed[0] = 0
            print("  [удалено всё]")
        return False

    if low in DELETE_CMDS:
        keyboard.press_and_release("ctrl+backspace")
        chars_typed[0] = max(0, chars_typed[0] - 6)
        print("  [удалено слово]")
        return False

    result = t
    for cmd, sym in PUNCT.items():
        result = re.sub(rf"(?i)\b{re.escape(cmd)}\b", sym, result)

    result = re.sub(r" ([.,!?:;])", r"\1", result)
    result = re.sub(r"([.,!?:;])([^\s\n])", r"\1 \2", result)

    if result and result[0].islower():
        result = result[0].upper() + result[1:]

    if result.strip():
        typed = type_text(result + " ")
        chars_typed[0] += typed
        return True
    return False


class VoiceInput:
    def __init__(self):
        print("Loading model...")
        vosk.SetLogLevel(-1)
        self.model = vosk.Model(MODEL_PATH)
        self.q = queue.Queue()
        self.recording = False

        # system tray icon
        self.tray = pystray.Icon(
            "voice_input",
            ICON_IDLE,
            "Voice Input — Alt+X",
            menu=pystray.Menu(
                pystray.MenuItem("Выход", self._quit)
            )
        )
        self.tray.run_detached()

        print(f"Ready!  Press  {HOTKEY.upper()}  to start / stop\n")

    def _quit(self):
        self.recording = False
        self.tray.stop()
        os._exit(0)

    def _audio_cb(self, indata, frames, t, status):
        self.q.put(bytes(indata))

    def _record_session(self):
        print(">>> LISTENING...  (Alt+X to stop)")
        rec = vosk.KaldiRecognizer(self.model, SAMPLE_RATE)
        rec.SetWords(False)

        last_partial = ""
        chars_typed = [0]

        with sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=BLOCK_SIZE,
                               dtype="int16", channels=1,
                               callback=self._audio_cb):
            while self.recording:
                try:
                    data = self.q.get(timeout=0.2)
                except queue.Empty:
                    continue

                if rec.AcceptWaveform(data):
                    res = json.loads(rec.Result())
                    text = res.get("text", "").strip()
                    if text:
                        print(f"\r  → {text}           ")
                        process_text(text, chars_typed)
                    last_partial = ""
                else:
                    partial = json.loads(rec.PartialResult()).get("partial", "")
                    if partial and partial != last_partial:
                        print(f"\r  … {partial}   ", end="", flush=True)
                        last_partial = partial

            res = json.loads(rec.FinalResult())
            text = res.get("text", "").strip()
            if text:
                print(f"\r  → {text}           ")
                process_text(text, chars_typed)

        print("\n<<< STOPPED\n")

    def toggle(self):
        if not self.recording:
            while not self.q.empty():
                try: self.q.get_nowait()
                except: break
            self.recording = True
            self.tray.icon = ICON_REC
            self.tray.title = "Voice Input — ЗАПИСЬ..."
            winsound.Beep(880, 120)   # высокий бип — старт
            threading.Thread(target=self._record_session, daemon=True).start()
        else:
            self.recording = False
            self.tray.icon = ICON_IDLE
            self.tray.title = "Voice Input — Alt+X"
            winsound.Beep(440, 200)   # низкий бип — стоп

    def run(self):
        keyboard.add_hotkey(HOTKEY, self.toggle, suppress=True)
        keyboard.wait()


if __name__ == "__main__":
    try:
        VoiceInput().run()
    except KeyboardInterrupt:
        print("\nExiting.")
    except Exception as e:
        print(f"Error: {e}")
        import traceback; traceback.print_exc()
        input("Press Enter to exit...")
