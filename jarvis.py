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
import os
import re
import subprocess
import webbrowser
import urllib.parse

import pyttsx3
import speech_recognition as sr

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
    """Listen on the mic and return lowercase text ('' if nothing understood)."""
    with sr.Microphone() as source:
        recognizer.adjust_for_ambient_noise(source, duration=0.3)
        try:
            audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
            return recognizer.recognize_google(audio).lower()
        except (sr.WaitTimeoutError, sr.UnknownValueError):
            return ""
        except sr.RequestError:
            speak("I can't reach the speech service. Check your internet.")
            return ""


# ---- Actions ----------------------------------------------------------------
def open_app(name: str):
    name = name.strip().lower()
    if name in WEBSITES:
        webbrowser.open(WEBSITES[name])
        return f"Opening {name}"
    if name in CUSTOM_APPS:
        target = CUSTOM_APPS[name]
        if target.startswith("http"):
            webbrowser.open(target)
        else:
            subprocess.Popen(target, shell=True)
        return f"Opening {name}"
    if open_app_by_name:
        try:
            open_app_by_name(name, match_closest=True, throw_error=True, output=False)
            return f"Opening {name}"
        except Exception:
            pass
    try:  # last resort: Windows start menu / PATH lookup
        subprocess.Popen(f'start "" "{name}"', shell=True)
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


# Only these actions can ever run. The AI picks from this list; it can't run arbitrary commands.
ACTIONS = {
    "open_app": open_app,
    "close_app": close_app,
    "search_web": search_web,
    "play_youtube": play_youtube,
}


# ---- Understanding commands ---------------------------------------------------
def simple_parse(text: str):
    """Fast offline rules for common phrases."""
    m = re.match(r"(open|launch|start)\s+(.+)", text)
    if m:
        return {"action": "open_app", "arg": m.group(2)}
    m = re.match(r"(close|quit|exit|kill)\s+(.+)", text)
    if m:
        return {"action": "close_app", "arg": m.group(2)}
    m = re.match(r"(search( for)?|google)\s+(.+)", text)
    if m:
        return {"action": "search_web", "arg": m.group(3)}
    m = re.match(r"play\s+(.+)", text)
    if m:
        return {"action": "play_youtube", "arg": m.group(1)}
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
    speak("Jarvis online.")
    print(f'Say "{WAKE_WORD}" followed by a command. Ctrl+C to quit.')
    while True:
        heard = listen()
        if WAKE_WORD not in heard:
            continue
        command = heard.split(WAKE_WORD, 1)[1].strip(" ,.")
        if not command:
            speak("Yes?")
            command = listen(timeout=6)
        if command in ("stop", "shut down", "goodbye", "exit"):
            speak("Goodbye.")
            break
        if command:
            handle(command)


if __name__ == "__main__":
    main()
