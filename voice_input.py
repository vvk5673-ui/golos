"""
Voice Input v3 — Vosk streaming + voice commands
Alt+Z = start / stop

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

import os, queue, threading, time, json, re
import sounddevice as sd
import vosk
import keyboard, pyperclip

# ── settings ───────────────────────────────────────────────
HOTKEY      = "alt+z"
MODEL_PATH  = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model")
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


def type_text(text: str) -> int:
    """Paste text via clipboard. Returns number of characters typed."""
    if not text:
        return 0
    pyperclip.copy(text)
    keyboard.press_and_release("ctrl+v")
    time.sleep(0.08)
    return len(text)


def process_text(text: str, chars_typed: list) -> bool:
    """
    Apply voice commands and type result.
    chars_typed is a 1-element list used as a mutable counter.
    Returns True if text was typed, False if it was a command.
    """
    t = text.strip()
    low = t.lower()

    # delete-all command
    if low in DELETE_ALL_CMDS:
        if chars_typed[0] > 0:
            for _ in range(chars_typed[0]):
                keyboard.press_and_release("backspace")
            chars_typed[0] = 0
            print("  [удалено всё]")
        return False

    # delete-word command
    if low in DELETE_CMDS:
        keyboard.press_and_release("ctrl+backspace")
        # approximate: subtract ~6 chars (average word length + space)
        chars_typed[0] = max(0, chars_typed[0] - 6)
        print("  [удалено слово]")
        return False

    # punctuation substitution
    result = t
    for cmd, sym in PUNCT.items():
        result = re.sub(rf"(?i)\b{re.escape(cmd)}\b", sym, result)

    # fix spaces: remove space before punctuation
    result = re.sub(r" ([.,!?:;])", r"\1", result)
    # add space after punctuation if missing
    result = re.sub(r"([.,!?:;])([^\s\n])", r"\1 \2", result)

    # capitalize first character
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
        print(f"Ready!  Press  {HOTKEY.upper()}  to start / stop\n")

    def _audio_cb(self, indata, frames, t, status):
        self.q.put(bytes(indata))

    def _record_session(self):
        print(">>> LISTENING...  (Alt+Z to stop)")
        rec = vosk.KaldiRecognizer(self.model, SAMPLE_RATE)
        rec.SetWords(False)

        last_partial = ""
        chars_typed = [0]   # mutable counter: total chars typed this session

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

            # flush tail on stop
            res = json.loads(rec.FinalResult())
            text = res.get("text", "").strip()
            if text:
                print(f"\r  → {text}           ")
                process_text(text, chars_typed)

        print("\n<<< STOPPED\n")

    def toggle(self):
        if not self.recording:
            # clear audio queue
            while not self.q.empty():
                try: self.q.get_nowait()
                except: break
            self.recording = True
            threading.Thread(target=self._record_session, daemon=True).start()
        else:
            self.recording = False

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
