import json
import subprocess
import sys


def test_json_lines_recover_after_bad_input(tmp_path):
    messages = [
        b"not JSON\n",
        b'{"jsonrpc":"2.0","id":0,"method":"hello","params":{}}\n',
        b'{"jsonrpc":"2.0","id":1,"method":"invalid","params":{}}\n',
        b'{"jsonrpc":"2.0","id":2,"method":"settings.save","params":{"theme":"light"}}\n',
    ]
    result = subprocess.run(
        [sys.executable, "-m", "engine.main", str(tmp_path)],
        input=b"".join(messages), capture_output=True, timeout=20, check=True)
    lines = [json.loads(line) for line in result.stdout.splitlines()]
    assert any(x.get("method") == "worker.reap" for x in lines)
    lines = [x for x in lines if "id" in x]
    assert len(lines) == 4
    assert lines[0]["id"] is None and "error" in lines[0]
    assert lines[1]["result"] == {"protocol": 1}
    assert lines[2]["id"] == 1 and "error" in lines[2]
    assert lines[3]["result"]["theme"] == "light"
