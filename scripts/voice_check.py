"""Windows-only, opt-in speech smoke test. No microphone, speaker output or network."""
from pathlib import Path
from queue import Queue, Empty
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import voice


def synthetic_script():
    # Feed a synthetic WAV through the production event loop. Only the audio devices
    # and finite-stream EOF behavior differ. No transcription is treated as a task.
    script = voice._SCRIPT
    assert script.count("$ear.SetInputToDefaultAudioDevice()") == 1
    assert script.count("$speaker.SetOutputToDefaultAudioDevice()") == 1
    script = script.replace("$speaker.SetOutputToDefaultAudioDevice()", r"""
    $wav = [IO.MemoryStream]::new()
    $sample = [System.Speech.Synthesis.SpeechSynthesizer]::new()
    $sample.SetOutputToWaveStream($wav)
    $words = [System.Speech.Synthesis.PromptBuilder]::new()
    $words.AppendText("What is the status of the project?")
    $words.AppendBreak([TimeSpan]::FromSeconds(4))
    $sample.Speak($words)
    $sample.SetOutputToNull()
    $sample.Dispose()
    $speaker.SetOutputToNull()
    """)
    # Supply the question once. Subsequent listening intervals reuse only
    # silence so the same transcript cannot be mistaken for a new utterance.
    script = script.replace("$ear.SetInputToDefaultAudioDevice()", r"""
        if ($played) {
          $silent = [IO.MemoryStream]::new([byte[]]::new(320000))
          $format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000,
            [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
            [System.Speech.AudioFormat.AudioChannel]::Mono)
          $ear.SetInputToAudioStream($silent, $format)
        } else {
          $wav.Position=0
          $ear.SetInputToWaveStream($wav)
          $played=$true
        }
    """)
    script = script.replace("if ($argsEvent.Error -or !$stopping)", "if ($argsEvent.Error)")
    if "DefaultAudioDevice" in script:
        raise RuntimeError("This check must never use Windows audio devices")
    return script


def check():
    script = synthetic_script()
    events, actions = [], Queue()
    service = SimpleNamespace(post=actions.put, emit=lambda n, p: events.append((n, p)))
    session = "offline-check"

    def send(action, **kwargs):
        voice.voice_control(service, dict(session=session, action=action, **kwargs))

    def wait_for(state, timeout=25):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            while events:
                name, event = events.pop(0)
                print(name, event, flush=True)
                if event.get("state") == "error":
                    raise RuntimeError(event["error"])
                if event.get("state") == state or (name == "voice.transcript" and state == "heard"):
                    return
            try:
                actions.get(timeout=.2)()
            except Empty:
                continue
        raise TimeoutError("Did not receive " + state)

    original = voice._SCRIPT
    try:
        voice._SCRIPT = script
        send("start", confirmed=True)
        wait_for("listening", timeout=70)
        wait_for("heard")
        send("mute")
        wait_for("muted")
        send("speak", text="There are no active jobs.")
        wait_for("speaking")
        wait_for("muted")
        send("unmute")
        wait_for("listening")
        send("end")
        wait_for("ended")
        assert not service.voice_active
        assert service.speech.child.poll() is not None
    finally:
        voice._SCRIPT = original
        if getattr(service, "speech", None):
            service.speech.close()


if __name__ == "__main__":
    check()
