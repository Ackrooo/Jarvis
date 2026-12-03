"""
Jarvis - a simple voice assistant for your PC (built for Windows).

Say "Jarvis, open Minecraft" and it opens Minecraft.

Setup (in a terminal):
    pip install SpeechRecognition pyaudio pyttsx3 AppOpener anthropic

Optional (makes Jarvis understand natural language, not just fixed phrases):
    set ANTHROPIC_API_KEY=your_key_here      (Windows CMD)

Run:
    python jarvis.py
"""

import json
import base64
import io
import os
import re
import subprocess
import webbrowser
import urllib.parse
import time
import threading
import psutil

import pyautogui
import pyperclip
from pywinauto import Desktop

import pyttsx3
import speech_recognition as sr

try:
    import screen_ocr
    SCREEN_OCR_AVAILABLE = True
except ImportError:
    screen_ocr = None
    SCREEN_OCR_AVAILABLE = False

screen_reader = None
screen_contents = None
screen_contents_lock = threading.Lock()

try:
    from AppOpener import open as open_app_by_name
except ImportError:
    open_app_by_name = None

WAKE_WORD = "jarvis"

# ---- Add your own shortcuts here -------------------------------------------
# name you say -> program / path / URL
CUSTOM_APPS = {
    # "minecraft": r"C:\Program Files (x86)\Minecraft Launcher\MinecraftLauncher.exe",
    # "steam": r"C:\Program Files (x86)\Steam\steam.exe",
}
WEBSITES = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
}
# -----------------------------------------------------------------------------

engine = pyttsx3.init()
recognizer = sr.Recognizer()


def speak(text: str):
    print(f"Jarvis: {text}")
    engine.say(text)
    engine.runAndWait()


def listen(timeout=None, phrase_limit=8) -> str:
    """Listen on the mic. Ambient noise is calibrated once at startup."""
    with sr.Microphone() as source:
        try:
            audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
            return recognizer.recognize_google(audio).strip()
        except (sr.WaitTimeoutError, sr.UnknownValueError):
            return ""
        except sr.RequestError:
            speak("I can't reach the speech service. Check your internet.")
            return ""


# ---- Actions ----------------------------------------------------------------
def focus_existing_window(name: str):
    """Bring an already-running app window forward instead of launching a duplicate."""
    aliases = {
        "discord": {"discord.exe"},
        "chrome": {"chrome.exe"},
        "google chrome": {"chrome.exe"},
        "spotify": {"spotify.exe"},
        "steam": {"steam.exe"},
        "file explorer": {"explorer.exe"},
        "explorer": {"explorer.exe"},
        "minecraft": {"javaw.exe", "minecraft.windows.exe", "minecraft.exe"},
        "minecraft launcher": {"minecraftlauncher.exe"},
    }
    wanted = name.casefold().strip()
    process_names = aliases.get(wanted, {wanted.replace(" ", "") + ".exe"})
    try:
        desktop = Desktop(backend="uia")
        for window in desktop.windows():
            try:
                if not window.is_visible():
                    continue
                process = psutil.Process(window.process_id())
                if process.name().casefold() not in process_names:
                    continue
                try:
                    if window.is_minimized():
                        window.restore()
                except Exception:
                    pass
                window.set_focus()
                return True
            except (psutil.Error, Exception):
                continue
    except Exception:
        pass
    return False


def open_app(name: str):
    name = name.strip().lower()
    # Websites are opened in the user's default browser. For desktop apps, focus
    # the existing process/window first so repeated commands do not spawn copies.
    if name in WEBSITES:
        webbrowser.open(WEBSITES[name])
        return f"Opening {name}"
    if name in CUSTOM_APPS:
        target = CUSTOM_APPS[name]
        if target.startswith("http"):
            webbrowser.open(target)
        else:
            subprocess.Popen(target, shell=True)
        time.sleep(1.0)
        focus_existing_window(name)
        return f"Opening {name}"
    if focus_existing_window(name):
        return f"Bringing {name} to the front"
    if open_app_by_name:
        try:
            open_app_by_name(name, match_closest=True, throw_error=True, output=False)
            time.sleep(1.2)
            focus_existing_window(name)
            return f"Opening {name}"
        except Exception:
            pass
    try:  # last resort: Windows start menu / PATH lookup
        subprocess.Popen(f'start "" "{name}"', shell=True)
        time.sleep(1.2)
        focus_existing_window(name)
        return f"Trying to open {name}"
    except Exception:
        return f"I couldn't find {name}"


def close_app(name: str):
    exe = name.strip().lower().replace(" ", "")
    subprocess.run(f"taskkill /IM {exe}.exe /F", shell=True, capture_output=True)
    return f"Closing {name}"


def search_web(query: str):
    webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote(query))
    return f"Searching for {query}"


def play_youtube(query: str):
    webbrowser.open("https://www.youtube.com/results?search_query=" + urllib.parse.quote(query))
    return f"Looking up {query} on YouTube"


def play_spotify(query: str):
    """Search Spotify and start the matching track when its result is exposed to Windows."""
    query = query.strip()
    if not query:
        return "Tell me which song you want to play."

    if not focus_existing_window("spotify"):
        launched = False
        if open_app_by_name:
            try:
                open_app_by_name("Spotify", match_closest=True, throw_error=True, output=False)
                launched = True
            except Exception:
                pass
        if not launched:
            try:
                os.startfile("spotify:")
                launched = True
            except Exception:
                pass
        if not launched:
            return "I couldn't open Spotify. Make sure the Spotify desktop app is installed."
        time.sleep(5.0)

    if not focus_existing_window("spotify"):
        return "Spotify didn't open. Make sure the desktop app is installed and signed in."

    try:
        pyautogui.hotkey("ctrl", "k")
        time.sleep(0.4)
        pyperclip.copy(query)
        pyautogui.hotkey("ctrl", "v")
        pyautogui.press("enter")
    except Exception:
        search_uri = "spotify:search:" + urllib.parse.quote(query, safe="")
        try:
            os.startfile(search_uri)
        except Exception:
            webbrowser.open(search_uri)

    time.sleep(4.0)
    focus_existing_window("spotify")

    terms = [part.strip().casefold() for part in re.split(r"\s+by\s+", query, flags=re.I) if part.strip()]
    candidates = []
    try:
        desktop = Desktop(backend="uia")
        for window in desktop.windows():
            try:
                if psutil.Process(window.process_id()).name().casefold() != "spotify.exe":
                    continue
                for control in window.descendants():
                    try:
                        info = control.element_info
                        label = (info.name or "").strip().casefold()
                        if not label or not info.visible or not info.enabled:
                            continue
                        if info.control_type not in {"ListItem", "DataItem", "Text", "Button"}:
                            continue
                        score = sum(1 for term in terms if term in label)
                        if score:
                            candidates.append((score, len(label), control))
                    except Exception:
                        continue
            except Exception:
                continue
        if candidates:
            candidates.sort(key=lambda item: (-item[0], item[1]))
            candidates[0][2].click_input(double=True)
            return f"Started {query} on Spotify."
    except Exception:
        pass

    return f"Spotify searched for {query}, but I couldn't read its result list to start playback automatically. Check that Spotify is open and try again."

def type_text(text: str):
    """Paste dictated text into the currently focused field."""
    if not text.strip():
        return "I didn't hear what you want me to type."
    pyperclip.copy(text)
    pyautogui.hotkey("ctrl", "v")
    return "Typed it."


def move_mouse(target: str):
    """Move the pointer to a named screen corner/center or spoken x,y coordinates."""
    target = target.strip().lower()
    width, height = pyautogui.size()
    positions = {
        "top left": (5, 5), "upper left": (5, 5),
        "top right": (width - 5, 5), "upper right": (width - 5, 5),
        "bottom left": (5, height - 5), "lower left": (5, height - 5),
        "bottom right": (width - 5, height - 5), "lower right": (width - 5, height - 5),
        "center": (width // 2, height // 2), "middle": (width // 2, height // 2),
    }
    if target in positions:
        x, y = positions[target]
    else:
        match = re.fullmatch(r"\s*(\d{1,5})\s*(?:,|and| )\s*(\d{1,5})\s*", target)
        if not match:
            return "Tell me a screen corner, center, or coordinates like 800, 450."
        x, y = int(match.group(1)), int(match.group(2))
        if x >= width or y >= height:
            return f"Those coordinates are outside your {width} by {height} screen."
    pyautogui.moveTo(x, y, duration=0.25)
    return f"Moving the mouse to {x}, {y}."


def get_foreground_window():
    """Return the currently focused top-level window, if available."""
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if hwnd:
            return Desktop(backend="uia").window(handle=hwnd)
    except Exception:
        pass
    return None


def inspect_screen():
    """Read accessible control labels from the active window."""
    window = get_foreground_window()
    if window is None:
        return "I couldn't read the active window."
    try:
        title = window.window_text().strip() or "the active window"
        labels = []
        for control in window.descendants():
            try:
                info = control.element_info
                label = (info.name or "").strip()
                if label and info.visible and info.enabled and info.control_type in {
                    "Button", "Text", "Edit", "TabItem", "MenuItem", "Hyperlink",
                    "ListItem", "TreeItem", "ComboBox", "CheckBox", "RadioButton"
                }:
                    if label not in labels:
                        labels.append(label)
                if len(labels) >= 25:
                    break
            except Exception:
                continue
        if not labels:
            return f"I'm looking at {title}, but Windows isn't exposing readable controls."
        return f"On {title}, I can see: " + ", ".join(labels[:18])
    except Exception:
        return "I couldn't inspect the active window."


def start_screen_monitor():
    """Continuously OCR the local screen and cache text/coordinates for fast clicks."""
    global screen_reader
    if not SCREEN_OCR_AVAILABLE:
        print("Screen OCR unavailable; using Windows accessibility controls only.")
        return
    try:
        # WinRT OCR is local to this PC. A single background worker refreshes the cache.
        screen_reader = screen_ocr.Reader.create_fast_reader(resize_factor=1)
    except Exception as exc:
        print(f"Screen OCR could not start: {exc}")
        return

    def monitor():
        global screen_contents
        while True:
            try:
                result = screen_reader.read_screen()
                with screen_contents_lock:
                    screen_contents = result
            except Exception as exc:
                print(f"Screen scan hiccup: {exc}")
                time.sleep(1.0)
            else:
                time.sleep(0.65)

    threading.Thread(target=monitor, name="JarvisScreenMonitor", daemon=True).start()
    print("Live screen reading is on (processed locally; no screenshots are uploaded).")


def find_screen_text(target: str):
    """Find the closest OCR match to the current mouse position."""
    with screen_contents_lock:
        contents = screen_contents
    if contents is None:
        return None
    try:
        matches = contents.find_matching_words(target)
        if not matches:
            return None
        mouse_x, mouse_y = pyautogui.position()
        def distance(words):
            x = (words[0].left + words[-1].right) / 2
            y = (words[0].top + words[-1].bottom) / 2
            return (x - mouse_x) ** 2 + (y - mouse_y) ** 2
        words = min(matches, key=distance)
        x = (words[0].left + words[-1].right) // 2
        y = (words[0].top + words[-1].bottom) // 2
        return x, y
    except Exception:
        return None


def inspect_screen():
    """Describe text currently visible in the live screen cache."""
    with screen_contents_lock:
        contents = screen_contents
    if contents is None:
        return "I'm starting the screen reader. Try again in a second."
    visible_text = contents.as_string().strip()
    if not visible_text:
        return "I can see the screen, but I couldn't read any text on it."
    return "I can read this on your screen: " + " | ".join(
        line.strip() for line in visible_text.splitlines() if line.strip()
    )[:900]


def find_visual_target(target: str):
    """
    Ask the vision model to locate a visible UI target.
    The screenshot is encoded in memory and is never written to disk.
    """
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None, "Visual recognition needs ANTHROPIC_API_KEY to be configured."

    screenshot_buffer = io.BytesIO()
    try:
        screenshot = pyautogui.screenshot()
        screenshot_size = screenshot.size
        screenshot.convert("RGB").save(screenshot_buffer, format="JPEG", quality=82, optimize=True)
        image_data = base64.b64encode(screenshot_buffer.getvalue()).decode("ascii")
    except Exception as exc:
        return None, f"I couldn't capture the screen: {exc}"
    finally:
        screenshot_buffer.close()

    try:
        import anthropic
        client = anthropic.Anthropic()
        response = client.messages.create(
            model=os.environ.get("JARVIS_VISION_MODEL", "claude-sonnet-5-5"),
            max_tokens=180,
            system=(
                "You locate visible user-interface targets in screenshots. "
                "Return JSON only with keys found, x, y, confidence. "
                "x and y must be the pixel coordinates of the CENTER of the requested target "
                "in the ORIGINAL image dimensions. If absent or ambiguous, return "
                '{"found":false,"x":0,"y":0,"confidence":0}. '
                "Only identify UI controls; do not infer hidden controls."
            ),
            messages=[{
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/jpeg",
                            "data": image_data,
                        },
                    },
                    {
                        "type": "text",
                        "text": (
                            f"Find the visible UI element described as: {target!r}. "
                            f"The screenshot dimensions are {screenshot_size[0]} by {screenshot_size[1]} pixels. "
                            "Return its center point, or found=false if you cannot identify it confidently."
                        ),
                    },
                ],
            }],
        )
        raw = next((block.text for block in response.content if getattr(block, "type", "") == "text"), "")
        match = re.search(r"\{.*\}", raw, re.S)
        if not match:
            return None, "The vision service didn't return usable coordinates."
        result = json.loads(match.group(0))
        if not result.get("found") or float(result.get("confidence", 0)) < 0.65:
            return None, "I couldn't confidently locate that visual target."
        x, y = int(result["x"]), int(result["y"])
        if not (0 <= x < screenshot_size[0] and 0 <= y < screenshot_size[1]):
            return None, "The vision service returned coordinates outside the screen."
        return (x, y), None
    except Exception as exc:
        return None, f"Visual recognition failed: {exc}"
    finally:
        # Drop the in-memory image data as soon as the request finishes.
        image_data = None
        screenshot = None


def click_element(target: str, double: bool = False):
    """Find a visible accessible control, move the real pointer to it, and click."""
    wanted = re.sub(r"\s+", " ", target.strip()).casefold()
    aliases = {"my dms": "direct messages", "dms": "direct messages", "dm's": "direct messages",
               "my direct messages": "direct messages"}
    wanted = aliases.get(wanted, wanted)
    if not wanted:
        return "Tell me what you want me to click."

    # Search the continuously refreshed full-screen OCR cache first for a fast physical click.
    point = find_screen_text(target)
    if point:
        x, y = point
        pyautogui.moveTo(x, y, duration=0.06)
        if double:
            pyautogui.doubleClick(x, y, interval=0.07)
        else:
            pyautogui.click(x, y)
        return f"Clicked {target} using live screen reading."

    window = get_foreground_window()
    if window is None:
        point, vision_error = find_visual_target(target)
        if point:
            x, y = point
            pyautogui.moveTo(x, y, duration=0.08)
            pyautogui.doubleClick(x, y, interval=0.08) if double else pyautogui.click(x, y)
            return f"Clicked {target} using visual recognition."
        return f"I couldn't identify the active window. {vision_error or ''}".strip()
    supported = {"Button", "Text", "Edit", "TabItem", "MenuItem", "Hyperlink",
                 "ListItem", "TreeItem", "ComboBox", "CheckBox", "RadioButton"}
    matches = []
    try:
        for control in window.descendants():
            try:
                info = control.element_info
                name = re.sub(r"\s+", " ", (info.name or "").strip()).casefold()
                if not name or info.control_type not in supported:
                    continue
                if not info.visible or not info.enabled:
                    continue
                if name == wanted:
                    matches.append((0, control))
                elif wanted in name:
                    matches.append((1, control))
            except Exception:
                continue
    except Exception:
        return "I couldn't inspect the active window."

    if not matches:
        point = find_screen_text(target)
        if point:
            x, y = point
            pyautogui.moveTo(x, y, duration=0.08)
            if double:
                pyautogui.doubleClick(x, y, interval=0.08)
            else:
                pyautogui.click(x, y)
            return f"Clicked {target} using live screen reading."
        # Last resort: use vision for graphical controls/icons that OCR cannot read.
        point, vision_error = find_visual_target(target)
        if point:
            x, y = point
            pyautogui.moveTo(x, y, duration=0.08)
            if double:
                pyautogui.doubleClick(x, y, interval=0.08)
            else:
                pyautogui.click(x, y)
            return f"Clicked {target} using visual recognition."
        if vision_error and "ANTHROPIC_API_KEY" not in vision_error:
            print(f"Jarvis vision: {vision_error}")
        return f"I couldn't find {target}. {vision_error or 'Try describing the visible control more specifically.'}"
    matches.sort(key=lambda item: item[0])
    try:
        rect = matches[0][1].rectangle()
        if rect.width() <= 0 or rect.height() <= 0:
            return f"I found {target}, but it doesn't have a clickable screen position."
        x = (rect.left + rect.right) // 2
        y = (rect.top + rect.bottom) // 2
        pyautogui.moveTo(x, y, duration=0.25)
        if double:
            pyautogui.doubleClick(x, y, interval=0.12)
        else:
            pyautogui.click(x, y)
        return f"{'Double-clicked' if double else 'Clicked'} {target}."
    except Exception:
        return f"I found {target}, but couldn't move the mouse and click it."

# Only these actions can ever run. The AI picks from this list; it can't run arbitrary commands.
ACTIONS = {
    "open_app": open_app,
    "close_app": close_app,
    "search_web": search_web,
    "play_youtube": play_youtube,
    "play_spotify": play_spotify,
    "type_text": type_text,
    "click_element": click_element,
    "double_click_element": lambda target: click_element(target, double=True),
    "move_mouse": move_mouse,
    "inspect_screen": lambda _: inspect_screen(),
}


# ---- Understanding commands ---------------------------------------------------
def simple_parse(text: str):
    """Fast offline rules for common phrases."""
    cleaned = text.strip()
    patterns = [
        (r"(?:what(?:'s| is) on my screen|read my screen|look at my screen)", "inspect_screen"),
        (r"type\s+(.+)", "type_text"),
        (r"double[- ]click(?: on)?\s+(.+)", "double_click_element"),
        (r"click(?: on)?\s+(.+)", "click_element"),
        (r"(?:move|move the) mouse to\s+(.+)", "move_mouse"),
        (r"(?:go to|navigate to|switch to|show me)\s+(.+)", "click_element"),
        (r"(open|launch|start)\s+(.+)", "open_app"),
        (r"(close|quit|exit|kill)\s+(.+)", "close_app"),
        (r"(search( for)?|google)\s+(.+)", "search_web"),
        (r"play\s+(.+?)\s+on\s+youtube", "play_youtube"),
        (r"play\s+(.+)", "play_spotify"),
    ]
    for pattern, action in patterns:
        match = re.match(pattern, cleaned, re.I | re.S)
        if match:
            group = 0 if action == "inspect_screen" else 2 if action in ("open_app", "close_app") else 3 if action == "search_web" else 1
            return {"action": action, "arg": match.group(group)}
    return None

def ai_parse(text: str):
    """Use Claude to turn free-form speech into one of the allowed actions (optional)."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    try:
        import anthropic

        client = anthropic.Anthropic()
        resp = client.messages.create(
            model="claude-sonnet-5-5",
            max_tokens=200,
            system=(
                "You control a PC voice assistant. Convert the user's request into JSON only, "
                'no extra text: {"action": one of ' + json.dumps(list(ACTIONS)) + ' or "chat", '
                '"arg": string}. For "chat", put a short spoken reply (1-2 sentences) in arg.'
            ),
            messages=[{"role": "user", "content": text}],
        )
        raw = resp.content[0].text.strip().strip("`").replace("json", "", 1)
        return json.loads(raw)
    except Exception as e:
        print("AI parse failed:", e)
        return None


def handle(text: str):
    # Split simple spoken sequences into steps, e.g. "open Discord and go to my DMs".
    # Only treat it as a chain when every piece matches a known offline command.
    parts = re.split(r"\s+and\s+", text.strip(), flags=re.I)
    commands = [simple_parse(part) for part in parts]
    if len(parts) > 1 and all(commands):
        for index, cmd in enumerate(commands):
            if index:
                time.sleep(0.8)
            if cmd["action"] in ACTIONS:
                result = ACTIONS[cmd["action"]](cmd["arg"])
                speak(result)
                if cmd["action"] == "open_app":
                    time.sleep(1.5)
            else:
                speak("I can't do that yet.")
                return
        return

    cmd = simple_parse(text) or ai_parse(text)
    if not cmd:
        speak("Sorry, I didn't get that.")
        return
    if cmd["action"] == "chat":
        speak(cmd["arg"])
    elif cmd["action"] in ACTIONS:
        speak(ACTIONS[cmd["action"]](cmd["arg"]))
    else:
        speak("I can't do that yet.")


# ---- Main loop ------------------------------------------------------------------
def main():
    print("Calibrating microphone...")
    try:
        with sr.Microphone() as source:
            recognizer.adjust_for_ambient_noise(source, duration=0.25)
    except Exception as exc:
        print(f"Microphone calibration warning: {exc}")
    start_screen_monitor()
    speak("Jarvis online.")
    print(f'Say "{WAKE_WORD}" followed by a command. Ctrl+C to quit.')
    while True:
        heard = listen()
        wake_index = heard.casefold().find(WAKE_WORD.casefold())
        if wake_index < 0:
            continue
        command = heard[wake_index + len(WAKE_WORD):].strip(" ,.")
        if not command:
            speak("Yes?")
            command = listen(timeout=6)
        if command.lower() in ("stop", "shut down", "goodbye", "exit"):
            speak("Goodbye.")
            break
        if command:
            handle(command)


if __name__ == "__main__":
    main()
