# Connect 3

A two-player memory game. Start a game, share the six-character ID and have your friend join in a separate tab or on another device. Keep your tab open. Reloading preserves your seat through session storage.

Picture three columns three spaces high. The creator starts. Tap or press 1, 2 or 3 to drop a piece in the left, middle or right column. Call out each accepted move. Full columns cost no turn. Three across, down or diagonally wins. Nine pieces without a winner means a draw.

For silent remote games, tick the remote option before starting. Each player sees only the opponent's latest column until they move. The server never sends a board or history, even after the game. Players can still take notes or record cues themselves.

## Run locally

From this folder with Python 3.12 installed, run

```sh
python -m pip install -r requirements.txt
python -m uvicorn main:app --host 0.0.0.0 --port 8000
```

Open http://localhost:8000 on the host. On the same trusted network, a friend can use the host's LAN IP in place of localhost. To play over the internet, deploy behind HTTPS with WebSocket forwarding. Limit room creation and connections before opening to public traffic.

## Server

FastAPI serves the HTML client, GET /health, POST /games, POST /games/{id}/join and /games/{id}/ws. The client generates a random private seat key separate from the shared ID. The server checks the seat, turn, move version and column inside a SQLite transaction. A socket checks for changes every 200 ms. Inactive games expire after 24 hours and are removed when a new game is created.

GoLoad can proxy the entire service to one backend on port 8000. Multiple processes on one machine must share the same local SQLite database (GAME_DB). Independent hosts with separate databases will lose access to rooms on failover. Use shared persistence such as Redis before scaling across hosts.

## Tests

Run `python -m unittest -v` from this directory. The suite starts a temporary server on port 18732 and uses two WebSocket clients per match.
