# Notes

How each stage works, in plain English, with one likely interview question.

## Stage 1: one server, values in memory

**What:** `Store` wraps a dictionary. `PUT /keys/{key}` saves a value and `GET /keys/{key}` reads it.

**Why:** Keeping storage apart from the web code means each can be tested and changed alone. `Store` raises `KeyError` for a missing key and the route turns that into a 404. An empty string is a real value, so it returns a 200.

**Question:** Why doesn't `Store` raise the 404 itself?

**Answer:** A 404 is a web idea, and `Store` only looks after data. Keeping them apart lets me test or reuse `Store` without a web server.

## Stage 2: the log file

**What:** Each save is added to the end of a file before it goes into memory and before the client gets a 200. At startup, the server repeats every save in the file to rebuild memory.

**Why:** Memory is wiped when the program stops. Writing to a file normally only hands the data to the operating system, which may keep it in memory for a while. `os.fsync` asks for it to be put on the disk itself. If that ever fails, the log refuses more writes, because we no longer know what is on disk.

**Question:** Why add to a log instead of rewriting a file of current values?

**Answer:** Adding a line is quick and never touches older data, so a crash can only damage the newest line. Rewriting the whole file gets slower as data grows, and a crash halfway could damage everything. The cost is that the log keeps growing, because this version never compacts it.

## Stage 3: recovering a damaged log

**What:** Every line now starts with a checksum, a short number worked out from the line's contents. At startup, a last line that was cut off is removed. Any other damage stops the server from starting.

**Why:** A crash can happen halfway through writing a line. That save was never confirmed, so removing it breaks no promise. A full line with a wrong checksum is different: it may have been confirmed, so quietly dropping it could lose real data. A person should look at it.

**Question:** How do you tell a crash from real corruption?

**Answer:** A line is written with its newline last, so a missing newline at the end of the file means the write was cut off. A complete line that fails its checksum, or a gap in the numbering, isn't what a cut-off write looks like, so I refuse to guess. A power cut can occasionally leave damage that looks like corruption. Then the server refuses to start, which is the safer mistake.

## Stage 4: three servers and the two-of-three rule

**What:** Server 1 is always the leader, and servers 2 and 3 are followers. The leader writes a save to its own disk, and one background thread per follower sends that follower whatever it is missing. A save is confirmed once two of the three servers have it on disk. Only then does it go into memory, where clients can read it.

**Why:** With every confirmed save on two disks, losing any one server can't lose the only copy. Waiting for all three would be safer still, but then one broken server would stop every save.

**How the rule is worked out:** Sort how far each server has got, highest first, and take the second number. If the servers are at 7, 5 and 2, two of them have reached 5, so everything up to 5 is confirmed.

**Catching up:** A follower replies with the last entry it has, and the leader sends what comes after that. This makes normal copying and catching up after a crash the same code.

**Leader restart:** The leader's log may end with saves that were never confirmed. It returns a 503 until a follower has everything in that log, so it never gives an answer it isn't sure of.

**Question:** If a client gets a 503 saying "not confirmed", was the value saved?

**Answer:** We don't know yet. It is in the leader's log, and it will be confirmed if a follower receives it later. The client can safely send the same save again if nobody else is writing to that key. Reporting it as failed would be wrong, because it could still appear later.

## Stage 5: testing real crashes

**What:** `test_crash.py` starts three real server processes and kills all of them while saves are arriving. After a restart, it checks that every confirmed save is still there. A second test kills the followers one at a time and checks that they catch up.

**Why:** The other tests run inside one Python process, so they can't show what happens when a server disappears without cleaning up.

**What this doesn't prove:** Killing a program is not the same as a power cut. The operating system is still running, so it can finish writing data the program handed over. `fsync` is there for power cuts, but these tests only check that it is called.

**Question:** What happens if the leader dies and never comes back?

**Answer:** The system stops accepting saves and reads, because the leader is fixed. Every confirmed save is still on at least one follower, so no data is lost, but someone has to recover it by hand. Fixing that needs automatic leader election, like in Raft. It also needs a way to stop an old leader that comes back from still acting as leader.

## Stage 6: the live demo

**What:** `python demo.py` starts the three real servers and a small web page that controls them. The page asks for the current state a few times a second. That state comes from three places: whether each process is alive, what is in each log file, and the leader's own answers to saves and reads.

**Why:** The page must show what really happened. The demo reads the log files directly, so it can show what is on a server's disk even when that server is dead. The page moves a dot only when a new entry has appeared in a follower's file. The real copy takes milliseconds, so the movement is a slowed-down replay.

**Shutting down:** The demo kills the process and then waits until its port is free, which shows the server has really gone. The servers also watch a pipe from the demo and exit when it closes, so none are left running if the demo itself is killed.

**Four results:** A save can be confirmed, not confirmed, not saved or unknown. "Unknown" is when the leader dies before answering. The save may be on its disk, so calling it failed could be wrong.

**Question:** Why does the page ask for updates repeatedly instead of using WebSockets?

**Answer:** Asking every 400 milliseconds is simple, and it recovers by itself if a request fails. WebSockets would send updates sooner, but the animation is slowed down anyway, so nobody would notice. With many visitors I would think again, because every open page makes the server read the logs each time.
