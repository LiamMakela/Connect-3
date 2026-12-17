import asyncio
import hashlib
import json
import os
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
DB = os.getenv("GAME_DB", "connect3.sqlite3")
DAY = 86400


def connect():
    return sqlite3.connect(DB, timeout=3)


with closing(connect()) as db:
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("""CREATE TABLE IF NOT EXISTS games(
        code TEXT PRIMARY KEY, host TEXT, guest TEXT, moves TEXT, updated INTEGER, cues INTEGER
    )""")


class Seat(BaseModel):
    key: str = Field(pattern=r"^[0-9a-f]{48}$")

    def digest(self):
        return hashlib.sha256(self.key.encode()).hexdigest()


def result(moves):
    board = [[0] * 3 for _ in range(3)]
    heights = [0] * 3
    for i, col in enumerate(moves):
        c = int(col) - 1
        board[heights[c]][c] = i % 2 + 1
        heights[c] += 1
    lines = board + list(zip(*board))
    lines += [[board[i][i] for i in range(3)], [board[i][2-i] for i in range(3)]]
    for a, b, c in lines:
        if a and a == b == c:
            return a
    return 0 if len(moves) == 9 else None


@app.get("/")
def home():
    return FileResponse(Path(__file__).with_name("index.html"))


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/games")
def create(seat: Seat, cues: bool = False):
    with closing(connect()) as db, db:
        now = int(time.time())
        db.execute("DELETE FROM games WHERE updated < ?", (now - DAY,))
        while True:
            code = ''.join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
            if db.execute("INSERT OR IGNORE INTO games VALUES(?,?,NULL,'',?,?)",
                          (code, seat.digest(), now, cues)).rowcount:
                return {"id": code}


def lookup(db, code):
    row = db.execute("SELECT host, guest, moves, cues FROM games WHERE code=? AND updated>=?",
                     (code, int(time.time()) - DAY)).fetchone()
    if not row:
        raise HTTPException(404, "Game missing or expired.")
    return row


@app.post("/games/{game_id}/join")
def join(game_id: str, seat: Seat):
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        host, guest, _, _ = lookup(db, game_id)
        key = seat.digest()
        if key not in (host, guest):
            if guest:
                raise HTTPException(409, "Both seats are taken.")
            db.execute("UPDATE games SET guest=?, updated=? WHERE code=?",
                       (key, int(time.time()), game_id))
        return {"id": game_id}


def state(code, key, action=None):
    with closing(connect()) as db, db:
        if action is not None:
            db.execute("BEGIN IMMEDIATE")
        host, guest, moves, cues = lookup(db, code)
        if key not in (host, guest):
            raise HTTPException(403, "Unknown player.")
        player = 1 if host == key else 2
        turn = len(moves) % 2 + 1
        outcome = result(moves)
        error = None
        if action is not None:
            if (not isinstance(action, dict) or type(action.get("column")) is not int
                    or action["column"] not in (1, 2, 3)):
                error = "Choose 1, 2 or 3."
            elif not guest or outcome is not None or player != turn or action.get("version") != len(moves):
                error = "Move unavailable."
            elif moves.count(str(action["column"])) == 3:
                error = "Column full. Choose again."
            else:
                moves += str(action["column"])
                db.execute("UPDATE games SET moves=?, updated=? WHERE code=?",
                           (moves, int(time.time()), code))
                turn = 3 - turn
                outcome = result(moves)
        if not guest:
            status = "waiting"
        elif outcome is not None:
            status = "draw" if outcome == 0 else "won" if outcome == player else "lost"
        else:
            status = "play" if player == turn else "watch"
        return dict(status=status, version=len(moves), player=player, error=error,
                    cues=bool(cues), cue=moves[-1] if cues and moves and status == "play" else None)


@app.websocket("/games/{game_id}/ws")
async def play(ws: WebSocket, game_id: str):
    await ws.accept()
    try:
        key = Seat(key=await asyncio.wait_for(ws.receive_text(), 8)).digest()
        previous = None
        action = None
        while True:
            view = await asyncio.to_thread(state, game_id, key, action)
            if view != previous or action is not None:
                await ws.send_json(view)
            if view["status"] in ("won", "lost", "draw"):
                await ws.close()
                return
            previous = view
            action = None
            try:
                message = await asyncio.wait_for(ws.receive_text(), 0.2)
                action = json.loads(message) if len(message) < 128 else {}
                if action is None:
                    action = {}
            except TimeoutError:
                pass
    except WebSocketDisconnect:
        pass
    except (ValueError, HTTPException, TimeoutError, KeyError):
        await ws.close(code=1008)
