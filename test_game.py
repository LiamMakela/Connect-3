import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from urllib.error import HTTPError
from websockets.sync.client import connect

URL = "http://127.0.0.1:18732"


def post(path, key):
    request = urllib.request.Request(URL + path, json.dumps({"key": key}).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=3) as response:
        return json.load(response)["id"]


def read(ws):
    data = json.loads(ws.recv(timeout=3))
    assert set(data) == {"version","cue","cues","status","error","player"}
    return data


class LiveGame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "main:app",
                                   "--port", "18732", "--log-level", "error"],
                                  env=dict(os.environ, GAME_DB=tmp.name + "/test.db"))
        cls.addClassCleanup(server.wait)
        cls.addClassCleanup(server.terminate)
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError("Test server failed")
            try:
                with urllib.request.urlopen(URL + "/health"):
                    return
            except OSError:
                time.sleep(.05)
        raise RuntimeError("Startup timeout")

    def match(self, moves, expected, cues=False):
        keys = [secrets.token_hex(24) for _ in range(2)]
        code = post("/games?cues="+str(cues), keys[0])
        path = "/games/"+code
        def seat(i):
            ws = connect(URL.replace("http:", "ws:")+path+"/ws", proxy=None)
            self.addCleanup(ws.close)
            ws.send(keys[i])
            return ws
        a = seat(0)
        self.assertEqual(read(a)["status"], "waiting")
        post(path+"/join", keys[1])
        with self.assertRaises(HTTPError) as err:
            post(path+"/join", secrets.token_hex(24))
        self.assertEqual(err.exception.code, 409)
        b = seat(1)
        self.assertEqual([read(a)["status"], read(b)["status"]], ["play", "watch"])
        b.send('{"column":1,"version":0}')
        self.assertTrue(read(b)["error"])
        for i, col in enumerate(moves):
            if i == 2:
                a.close()
                a = seat(0)
                self.assertEqual(read(a)["version"], i)
            current = [a,b][i%2]
            if i==3 and moves.startswith("111"):
                current.send('{"column":1,"version":3}')
                self.assertIn("full", read(current)["error"])
            current.send(json.dumps(dict(column=int(col),version=i)))
            views = [read(a), read(b)]
            for j,v in enumerate(views):
                self.assertEqual(v["version"], i+1)
                self.assertEqual(v["cue"], col if cues and j!=i%2 and i+1<len(moves) else None)
        self.assertEqual([v["status"] for v in views],expected)

    def test_vertical(self):
        self.match("12121", ["won","lost"], True)

    def test_horizontal(self):
        self.match("11223", ["won","lost"])

    def test_diagonal(self):
        self.match("1223313", ["won","lost"])

    def test_draw(self):
        self.match("111223332", ["draw","draw"])

    def test_guest(self):
        self.match("121232", ["lost","won"])
