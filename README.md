# crash-proof-db

A small key-value database that keeps three copies of its data, written in Python with FastAPI. A save is confirmed only once two of the three servers have it on disk, so a confirmed save survives the loss of any one server.

I built it to learn how replicated databases work, so it uses no database or consensus library. [NOTES.md](NOTES.md) explains each stage and the reasons behind it.

## See it work

These pictures are from the [live demo](#live-demo), which controls three real server processes.

### 1. All three servers running

![The demo page with the leader, follower A and follower B all running. Each log lists Teal then Green, and the latest save, Green, is confirmed.](docs/images/1-all-running.png)

Each save goes to the leader, which copies it to both followers. All three logs match, so every save is on three disks.

### 2. Follower A is shut down, and saving still works

![Follower A is shut down with two entries in its log. The leader and follower B are running with five entries each, and the latest save, Blue, is confirmed.](docs/images/2-follower-down.png)

The leader and follower B both have the new saves on disk. That is two of the three, so the saves are confirmed without follower A.

### 3. Follower A catches up

![Follower A has restarted and is marked as catching up. Dots numbered 3, 4 and 5 are moving from the leader towards it.](docs/images/3-catching-up.png)

After its restart, follower A tells the leader the last entry it has, and the leader sends the three it missed. The dots are a slowed-down replay of entries that have already reached its disk.

### 4. All three match again

![All three servers are running, and each log lists the same five entries: Teal, Green, Coral, Amber and Blue.](docs/images/4-all-matching.png)

Follower A now has every save it missed, in the same order as the others.

### 5. Both followers are down, so a save is not confirmed

![Both followers are shut down. The latest save, Plum, is marked not confirmed and appears only in the leader's log. Reading still gives Blue.](docs/images/5-not-confirmed.png)

Only the leader has Plum on disk, and one copy is not enough to confirm it. Reading still gives Blue, the last confirmed save, and Plum will be confirmed if a follower comes back.

## How a save works

1. The client sends the save to the leader (server 1).
2. The leader adds it to its log file and forces it to disk with `fsync`.
3. The leader sends it to both followers, which do the same.
4. Once one follower replies, two servers have the save on disk. The leader makes it readable and returns a 200.

If no follower replies within 3 seconds, the client gets a 503. The save is then unconfirmed, and may still go through later.

## Live demo

```powershell
python demo.py
```

This one command starts all three servers and opens a page in your browser. It needs the setup from [Run it](#run-it) first. Press Ctrl+C to stop everything.

On the page you can save a colour, shut down or restart any server, and watch what happens:

- Shutting down a server really kills its process.
- Each log is read from that server's own file.
- A dot moves only after its entry has reached a follower's disk. The movement is slowed down so you can see it.

If the leader is down, saving and reading pause until it's back.

The demo uses ports 8100 to 8103 on `127.0.0.1`. If those are taken, choose others with `--port`. Each run starts empty and uses a temporary folder.

## Run it

You need Python 3.10 or newer. These commands are for Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

To run the servers without the demo, start each one in its own terminal, with the environment activated:

```powershell
python server.py 1
python server.py 2
python server.py 3
```

Then save and read a value:

```powershell
Invoke-RestMethod -Method Put http://127.0.0.1:8001/keys/name -ContentType application/json -Body '{"value": "Ada"}'
Invoke-RestMethod http://127.0.0.1:8001/keys/name
```

Try stopping server 3 and saving again: it still works. Stop server 2 as well and saves return a 503 until one of them is back.

## Test it

```powershell
python -m pytest
```

The tests include killing all three server processes while saves are arriving, then checking that every confirmed save is still there after a restart.

## Files

| File | Job |
| --- | --- |
| `store.py` | Holds confirmed values in memory |
| `log.py` | Writes saves to disk and recovers them after a crash |
| `leader.py` | Copies saves to followers and applies the two-of-three rule |
| `follower.py` | Accepts copies from the leader |
| `main.py` | The HTTP routes |
| `server.py` | Starts one server |
| `cluster.py` | Starts, kills and inspects the three servers for the demo |
| `demo.py` | Runs the demo and its page |
| `static/` | The demo page: plain HTML, CSS and JavaScript |

## Limits

- The leader is fixed. If it stops, the database is unavailable until it returns.
- If the leader's disk is lost, its log must be restored by hand. The leader refuses requests when it sees that a follower is ahead of it, but it can't detect every case.
- The log is never compacted, so it keeps growing, and each server also holds the whole log in memory.
- The demo has no limits on who can shut servers down, so it is not ready to go online.
- There is no login or encryption, so the servers only listen on `127.0.0.1`.
