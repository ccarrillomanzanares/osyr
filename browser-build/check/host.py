#!/usr/bin/python3
"""The native messaging host of the check: answers hello with pong and writes what it heard to $OSYR_CHECK_RESULT."""
import json
import os
import struct
import sys

heard = {}
while True:
    head = sys.stdin.buffer.read(4)
    if len(head) < 4:
        break
    message = json.loads(sys.stdin.buffer.read(struct.unpack("=I", head)[0]))
    heard[message["step"]] = message
    if message["step"] == "hello":
        reply = json.dumps({"pong": 42}).encode()
        sys.stdout.buffer.write(struct.pack("=I", len(reply)) + reply)
        sys.stdout.buffer.flush()
    else:
        with open(os.environ["OSYR_CHECK_RESULT"] + ".tmp", "w") as f:
            json.dump(heard, f)
        os.rename(os.environ["OSYR_CHECK_RESULT"] + ".tmp", os.environ["OSYR_CHECK_RESULT"])
