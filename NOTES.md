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
