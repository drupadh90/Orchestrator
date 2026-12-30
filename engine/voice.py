"""Offline Windows speech. The command is constant. Only JSON crosses the child's pipes."""
import base64
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import threading

from engine.config import scrub

# PowerShell 5.1 hosts the .NET Framework System.Speech runtime already shipped with Windows.
# No command line contains transcripts or reply text. SpeakAsync(string) treats replies as plain text.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$encoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = $encoding
function Publish-Speech([string]$state, [string]$text='') {
  [Console]::WriteLine((ConvertTo-Json -Compress -InputObject @{state=$state; text=$text}))
}
$stage = 'framework'
try {
  Add-Type -AssemblyName System.Speech
  $stage = 'recognizer'
  $engines = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
  if (!$engines.Count) { throw 'recognizer' }
  $match = $engines[0]
  foreach ($engine in $engines) {
    if ($engine.Culture.Name -eq [Globalization.CultureInfo]::CurrentUICulture.Name) { $match=$engine }
  }
  $ear = [System.Speech.Recognition.SpeechRecognitionEngine]::new($match)
  $ear.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
  $stage = 'synthesizer'
  $speaker = [System.Speech.Synthesis.SpeechSynthesizer]::new()
  if (!$speaker.GetInstalledVoices().Count) { throw 'synthesizer' }
  $speaker.SetOutputToDefaultAudioDevice()
  Register-ObjectEvent -InputObject $ear -EventName SpeechRecognized -SourceIdentifier Heard | Out-Null
  Register-ObjectEvent -InputObject $ear -EventName RecognizeCompleted -SourceIdentifier Stopped | Out-Null
  Register-ObjectEvent -InputObject $speaker -EventName SpeakCompleted -SourceIdentifier Spoken | Out-Null
  $inputPipe = [IO.StreamReader]::new([Console]::OpenStandardInput(), $encoding)
  $next = $inputPipe.ReadLineAsync()
  $muted = $false
  $recording = $false
  $stopping = $false
  $talking = $false
  $replyText = ''
  $lastState = ''
  $idleWatch = [Diagnostics.Stopwatch]::StartNew()
  while ($idleWatch.Elapsed.TotalSeconds -lt 120) {
    if ($next.IsCompleted) {
      $command = $next.GetAwaiter().GetResult()
      if (!$command) { break }
      $next = $inputPipe.ReadLineAsync()
      $data = ConvertFrom-Json -InputObject $command
      $idleWatch.Restart()
      switch ($data.action) {
        'mute' { $muted=$true }
        'unmute' { $muted=$false }
        'speak' { $replyText=$data.text }
      }
    }
    if ($recording -and !$stopping -and ($muted -or $replyText)) {
      $stopping=$true
      $ear.RecognizeAsyncCancel()
    }
    foreach ($eventItem in @(Get-Event)) {
      $argsEvent = $eventItem.SourceEventArgs
      switch ($eventItem.SourceIdentifier) {
        'Heard' {
          if (!$muted -and !$stopping -and !$talking -and $recording -and $argsEvent.Result.Text) {
            $idleWatch.Restart()
            Publish-Speech 'heard' $argsEvent.Result.Text
          }
        }
        'Stopped' {
          if ($argsEvent.Error -or !$stopping) { throw 'microphone' }
          $ear.SetInputToNull()
          $recording=$false
          $stopping=$false
        }
        'Spoken' {
          if ($argsEvent.Error) { throw 'synthesizer' }
          $talking=$false
          $idleWatch.Restart()
        }
      }
      Remove-Event -EventIdentifier $eventItem.EventIdentifier
    }
    if (!$recording -and !$talking) {
      if ($replyText) {
        $stage = 'synthesizer'
        $talking=$true
        $null=$speaker.SpeakAsync([string]$replyText)
        $replyText=''
      } elseif (!$muted) {
        $stage = 'microphone'
        $ear.SetInputToDefaultAudioDevice()
        $ear.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Multiple)
        $recording=$true
      }
    }
    $state = if ($talking) { 'speaking' } elseif ($recording) { 'listening' } else { 'muted' }
    if ($state -ne $lastState) {
      Publish-Speech $state
      $lastState=$state
    }
    [Threading.Thread]::Sleep(60)
  }
  Publish-Speech 'ended'
} catch {
  Publish-Speech 'error' $stage
} finally {
  if ($ear) { $ear.Dispose() }
  if ($speaker) { $speaker.Dispose() }
}
"""

_TIPS = {
    "framework": "Windows PowerShell and the .NET Framework System.Speech library are required.",
    "recognizer": "Install speech recognition for your language in Windows Settings, then reopen the call.",
    "synthesizer": "Check the Windows default audio output and install a text-to-speech voice.",
    "microphone": "Check your default microphone and Windows Privacy & security → Microphone → desktop apps.",
}


def _spawn():
    if os.name != "nt":
        raise ValueError("Local calls need Windows with a speech language pack and a voice.")
    root = Path(os.environ["SYSTEMROOT"])
    host = root / "System32/WindowsPowerShell/v1.0"
    env = {name: os.environ[name] for name in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE",
                                              "LOCALAPPDATA", "APPDATA", "PROGRAMDATA") if name in os.environ}
    env["PSModulePath"] = str(host / "Modules")
    script = base64.b64encode(_SCRIPT.encode("utf-16le")).decode("ascii")
    from engine.protocols import _windows_job
    try:
        process = subprocess.Popen(
            [str(host / "powershell.exe"), "-NoProfile", "-NonInteractive", "-EncodedCommand", script],
            cwd=host, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            return process, _windows_job(process)
        except Exception:
            process.kill()
            process.wait(timeout=3)
            raise
    except OSError:
        raise ValueError("Could not start Windows speech. Check that Windows PowerShell is available.") from None


class Speech:
    def __init__(self, service, session):
        self.service, self.session = service, session
        self.outgoing = queue.Queue(8)
        self.muted = False
        self.closed = False
        self.child, self.release = _spawn()
        # Loading the dictation grammar on a fresh Windows profile can exceed
        # 20 seconds. The call can still be ended while the recognizer starts.
        self.ready = False
        self.startup = threading.Timer(60, lambda: service.post(self._startup_timeout))
        self.startup.daemon = True
        service.voice_active = True
        service.speech = self
        try:
            self.startup.start()
            threading.Thread(target=self._write, daemon=True, name="speech-input").start()
            threading.Thread(target=self._read, daemon=True, name="speech-output").start()
        except Exception:
            self.close()
            raise

    def send(self, action, text):
        if self.closed:
            raise ValueError("This call has ended.")
        try:
            self.outgoing.put_nowait((json.dumps({"action": action, "text": text}) + "\n").encode())
        except queue.Full:
            raise ValueError("Speech controls are busy. Try again in a moment.") from None
        if action in ("mute", "unmute"):
            self.muted = action == "mute"

    def _write(self):
        try:
            with self.child.stdin as stream:
                while not self.closed and (packet := self.outgoing.get()) is not None:
                    stream.write(packet)
                    stream.flush()
        except OSError:
            self.service.post(lambda: self._finish("Windows speech input closed unexpectedly."))

    def _read(self):
        try:
            with self.child.stdout as stream:
                while not self.closed and (line := stream.readline(65537)):
                    if len(line) > 65536:
                        break
                    data = json.loads(line)
                    state, text = data["state"], data["text"]
                    if not isinstance(state, str) or not isinstance(text, str):
                        break
                    self.service.post(lambda s=state, t=text: self._event(s, t))
        except (OSError, ValueError, KeyError, TypeError):
            pass
        finally:
            self.service.post(lambda: self._finish("Windows speech closed unexpectedly. Check audio and language settings."))

    def _startup_timeout(self):
        # Cancelling a timer cannot withdraw a callback already in the queue.
        if not self.ready:
            self._finish("Windows speech did not start. Check your microphone and installed language pack.")

    def _event(self, state, text):
        if self.closed:
            return
        if state == "error":
            self._finish(_TIPS.get(text, "Windows speech is unavailable."))
        elif state == "ended":
            self._finish()
        elif state == "heard":
            if not self.muted and text.strip():
                self.service.emit("voice.transcript", {"session": self.session, "text": scrub(text.strip()[:8000])})
        elif state in ("muted", "speaking", "listening"):
            self.ready = True
            self.startup.cancel()
            self.service.emit("voice.state", {"session": self.session, "state": state})
        else:
            self._finish("Unexpected local speech state.")

    def _finish(self, reason=""):
        if not self.closed:
            self.close()
            self.service.emit("voice.state", {"session": self.session, "state": "error" if reason else "ended",
                                              "error": reason})

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.service.voice_active = False
        self.startup.cancel()
        self.release()  # Closing the job terminates speech immediately, including blocked microphone operations.
        try:
            self.outgoing.put_nowait(None)
        except queue.Full:
            pass
        try:
            self.child.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.child.kill()
            self.child.wait(timeout=1)


def voice_control(service, params):
    action, session = params.get("action"), params.get("session")
    if not isinstance(session, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", session):
        raise ValueError("Invalid call identifier.")
    current = getattr(service, "speech", None)
    if action == "start":
        if params.get("confirmed") is not True:
            raise ValueError("Confirm using the Windows microphone before starting a call.")
        if current and not current.closed:
            if current.session == session:
                return True
            raise ValueError("End the current call before starting another.")
        if not service.post:
            raise ValueError("Start the desktop app to make calls.")
        Speech(service, session)
    elif not current or current.closed or current.session != session:
        if action == "end":
            return False
        raise ValueError("Start a call first.")
    elif action == "end":
        current._finish()
    elif action in ("mute", "unmute"):
        current.send(action, "")
    elif action == "speak":
        text = params.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("A spoken reply must contain text.")
        current.send(action, scrub(text.strip())[:700])
    else:
        raise ValueError("Unknown local speech action.")
    return True
