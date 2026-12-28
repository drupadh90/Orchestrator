"""Versioned, owner-published binary metadata. No model URLs come from the UI."""
import hashlib
import os
from pathlib import Path
import shutil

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


def verified(path, asset, check=lambda: None):
    if length(path) != asset["size"]:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while block := source.read(MIB):
            check()
            digest.update(block)
    return digest.hexdigest() == asset["sha256"]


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
    return request.build_opener(HTTPSOnly()).open(request.Request(url, headers=headers), timeout=25)


def fetch(folder: Path, asset, progress, check):
    """Only a bounded, fully authenticated file may replace the destination."""
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / asset["file"]
    partial = path.with_name(path.name + ".part")
    for file in (path, partial):
        if file.is_symlink() or (file.exists() and (not file.is_file() or file.stat().st_nlink != 1)):
            raise ValueError("Use regular files in the brain directory")
    check()
    if verified(path, asset, check):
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
        with _response(asset["url"], start) as res:
            if res.status == 200:
                # No Range support. Keep the previous partial if even a restart cannot fit.
                start = 0
                if shutil.disk_usage(folder).free + length(partial) < size + 128 * MIB:
                    raise ValueError("Not enough space to restart the download")
            elif (res.status != 206 or
                  res.headers.get("Content-Range") != f"bytes {start}-{size - 1}/{size}"):
                raise ValueError("Invalid resume range. Retry the download")
            if res.headers.get("Content-Length") not in (None, str(size - start)):
                raise ValueError("Unexpected download size. Retry the download")
            with partial.open("ab" if start else "wb") as output:
                while block := res.read(MIB):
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
        raise ValueError("Download interrupted. Retry to resume")
    if not verified(partial, asset, check):
        partial.unlink(missing_ok=True)
        raise ValueError("SHA256 mismatch. Nothing installed. Retry the download")
    check()
    partial.replace(path)
