"""Versioned, owner-published binary metadata. No model URLs come from the UI."""
import hashlib
import os
from pathlib import Path
import shutil
import threading

MIB = 1024 * 1024


def _qwen(size, owner, revision, length, digest, ram, context):
    name = f"Qwen3-{size}B"
    filename = f"{name}-Q4_K_M.gguf"
    return dict(name=f"{name} Q4_K_M", file=filename, size=length, sha256=digest, ram=ram, context=context,
                url=f"https://huggingface.co/{owner}/{name}-GGUF/resolve/{revision}/{filename}")


TIERS = {
    "low": _qwen("0.6", "unsloth", "50968a4468ef4233ed78cd7c3de230dd1d61a56b", 396705472,
                 "ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a", "0.5–1 GB", 2048),
    "balanced": _qwen("4", "Qwen", "bc640142c66e1fdd12af0bd68f40445458f3869b", 2497280256,
                      "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5", "2.7–3.3 GB", 3072),
    "performance": _qwen("8", "Qwen", "7c41481f57cb95916b40956ab2f0b139b296d974", 5027783488,
                         "d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785", "5.4–6.2 GB", 4096),
}
RUNTIME = dict(file="llama-b13735-bin-win-cpu-x64.zip", size=27794999,
               sha256="00c6c040dd4937e81dd1a0c9960a2e7c26d6b72eb80c0c69d4c42e1f679c21fc",
               url="https://github.com/ggml-org/llama.cpp/releases/download/b13735/llama-b13735-bin-win-cpu-x64.zip")


def length(path):
    try:
        return path.stat().st_size if not path.is_symlink() and path.is_file() else 0
    except OSError:
        return 0



# This in-memory cache cannot be populated through an editable sidecar file.
# An absent, replaced or modified asset must pass SHA-256 before use.
_digests = {}


def stamp(path):
    try:
        st = path.stat(follow_symlinks=False)
        if path.is_symlink() or not path.is_file() or st.st_nlink != 1:
            return None
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns
    except OSError:
        return None


def cached(path, asset):
    identity = stamp(path)
    if not identity or identity[2] != asset["size"]:
        return False
    hit = _digests.get(path)
    return hit[2] if hit and hit[:2] == (identity, asset["sha256"]) else None


def verified(path, asset, check=lambda: None, *, fresh=False):
    if not fresh:
        hit = cached(path, asset)
        if hit is not None:
            return hit
    initial = stamp(path)
    if not initial or initial[2] != asset["size"]:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while block := source.read(MIB):
            check()
            digest.update(block)
    if not initial or initial != stamp(path):
        raise ValueError(f"{path.name} changed during verification. Retry.")
    valid = digest.hexdigest() == asset["sha256"]
    if len(_digests) >= 128:
        _digests.clear()
    _digests[path] = initial, asset["sha256"], valid
    return valid


def _response(url, start):
    # Accept the hosts' normal signed CDN redirects. Never use ambient API keys,
    # URL credentials, cookies or a redirect to cleartext.
    from urllib import request

    class HTTPSOnly(request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not newurl.startswith("https://"):
                raise ValueError("Unsafe model download redirect")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    headers = {"Accept-Encoding": "identity"}
    if start:
        headers["Range"] = f"bytes={start}-"
    return request.build_opener(HTTPSOnly()).open(request.Request(url, headers=headers), timeout=120)



class Interrupted(ValueError):
    """Premature EOF can be resumed. Bad lengths and invalid ranges cannot."""


# Network calls can block inside DNS, TLS or read() for two minutes. A bounded
# reader may outlive cancellation, but it never has access to the output file.
_slots = threading.BoundedSemaphore(3)


def _stream(url, offset, check):
    from queue import Empty, Full, Queue
    queue = Queue(2)
    stopped = threading.Event()

    def send(value):
        while not stopped.is_set():
            try:
                queue.put(value, timeout=.1)
                return True
            except Full:
                pass
        return False

    def read():
        try:
            with _response(url, offset) as response:
                if not send((response.status, response.headers)):
                    return
                while not stopped.is_set():
                    data = response.read1(256 * 1024)
                    if not send(data) or not data:
                        break
        except Exception as exc:
            send(exc)
        finally:
            _slots.release()

    if not _slots.acquire(blocking=False):
        raise TimeoutError("Previous download connections are still closing")
    try:
        threading.Thread(target=read, daemon=True, name="brain-http").start()
    except RuntimeError:
        _slots.release()
        raise
    try:
        while True:
            check()
            try:
                part = queue.get(timeout=.1)
            except Empty:
                continue
            if isinstance(part, Exception):
                raise part
            if not part:
                return
            yield part
    finally:
        stopped.set()


def fetch(folder: Path, asset, progress, check):
    """Only a bounded, fully authenticated file may replace the destination."""
    from contextlib import closing
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / asset["file"]
    partial = path.with_name(path.name + ".part")
    for file in (path, partial):
        if file.is_symlink() or (file.exists() and (not file.is_file() or file.stat().st_nlink != 1)):
            raise ValueError("Use regular files in the brain directory")
    check()
    # An explicit repair must read the installed bytes even on a cache hit.
    # Leave the installed file in place until its replacement passes verification.
    if verified(path, asset, check, fresh=True):
        return
    size = asset["size"]
    start = length(partial)
    if start > size:
        partial.unlink()
        start = 0
    if start < size:
        if shutil.disk_usage(folder).free < size - start + 128 * MIB:
            raise ValueError("Free disk space for this download and 128 MiB of runtime files")
        progress(start)
        with closing(_stream(asset["url"], start, check)) as chunks:
            status, headers = next(chunks)
            if status == 200:
                start = 0
                if shutil.disk_usage(folder).free + length(partial) < size + 128 * MIB:
                    raise ValueError("Not enough space to restart the download")
            elif (status != 206 or
                  headers.get("Content-Range") != f"bytes {start}-{size - 1}/{size}"):
                raise ValueError("Invalid resume range. Retry the download")
            if headers.get("Content-Length") not in (None, str(size - start)):
                raise ValueError("Unexpected download size. Retry the download")
            with partial.open("ab" if start else "wb") as output:
                for block in chunks:
                    check()
                    start += len(block)
                    if start > size:
                        raise ValueError("Download exceeds the expected size")
                    output.write(block)
                    progress(start)
                output.flush()
                os.fsync(output.fileno())
    check()
    if length(partial) != size:
        raise Interrupted("Download interrupted. Retry to resume")
    if not verified(partial, asset, check):
        # A whole-file mismatch cannot tell us which ranges are corrupt.
        # Keep the suspect bytes outside the resumable path, including on restart.
        from uuid import uuid4
        quarantine = partial.with_name(f"{partial.name}.{uuid4().hex}.quarantine")
        partial.rename(quarantine)
        _digests.pop(partial, None)
        raise ValueError(f"SHA256 mismatch. Quarantined {quarantine.name} in the model folder. "
                         "Nothing installed. Retry to start a fresh download.")
    check()
    before = stamp(partial)
    partial.replace(path)
    after = stamp(path)
    if before and after and before[:4] == after[:4]:
        _digests[path] = after, asset["sha256"], True
