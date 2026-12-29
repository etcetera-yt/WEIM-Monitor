"""Pulls six CAISO OASIS reports on a timer and writes weim_data.js,
which WEIM_RSE_Monitor.html reads. Standard library only. Close the window to stop.
When the page asks for a past day, it is pulled once and kept in the history folder.

The Excel workbook's four reports, plus the RTPD (15-minute) tie transfers and limits,
with the same date range and 6-second spacing.
Use "python update_data.py --once" for a single pull."""
import csv, datetime as dt, io, json, os, re, sys, threading, time, urllib.request, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BAA = "GWA"          # balancing authority to pull
DAYS = 2             # today and tomorrow (Pacific)
CYCLE_SECONDS = 170  # start-to-start time between refreshes
SPACING_SECONDS = 6  # OASIS rejects calls made too close together
PORT = 47613         # local port the page uses to ask for past days (same number in the HTML)

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "weim_data.js")
HISTORY = os.path.join(HERE, "history")
FEEDS = [
    ("flex", "ENE_EIM_FLEX_RAMP_INPUT&version=15&market_run_id=RTM&snapshot_indicator=ALL"),
    ("capacity", "WEIM_RSE_CAPACITY_TEST&version=15&market_run_id=RTM&snapshot_indicator=ALL"),
    ("tie", "ENE_EIM_TRANSFER_TIE&version=4&market_run_id=RTD"),
    ("limits", "ENE_EIM_TRANSFER_LIMITS_TIE&version=5&market_run_id=RTD"),
    ("tie15", "ENE_EIM_TRANSFER_TIE&version=4&market_run_id=RTPD"),
    ("limits15", "ENE_EIM_TRANSFER_LIMITS_TIE&version=5&market_run_id=RTPD"),
]
HOUR = dt.timedelta(hours=1)


def to_pacific(utc):
    """Naive UTC -> naive Pacific prevailing time (second Sunday March to first Sunday November)."""
    std = utc - 8 * HOUR
    mar1, nov1 = dt.datetime(std.year, 3, 1), dt.datetime(std.year, 11, 1)
    start = mar1 + dt.timedelta(days=(6 - mar1.weekday()) % 7 + 7, hours=2)
    end = nov1 + dt.timedelta(days=(6 - nov1.weekday()) % 7, hours=1)
    return std + HOUR if start <= std < end else std


def midnight_utc(day):
    m = dt.datetime.combine(day, dt.time())
    return m + 7 * HOUR if to_pacific(m + 7 * HOUR) == m else m + 8 * HOUR


def num(s):
    return float(s) if s not in (None, "") else None


def parse(key, r):
    direction = {"E": "Export", "I": "Import"}
    # Hour ending counts hours since Pacific midnight, so clock-change days run to HE23 or HE25
    utc = dt.datetime.fromisoformat(r["INTERVAL_START_GMT"][:19])
    date = to_pacific(utc).date()
    day, he = date.isoformat(), (utc - midnight_utc(date)) // HOUR + 1
    if key in ("tie", "limits", "tie15", "limits15"):  # interval: 1 to 12 for RTD, 1 to 4 for RTPD
        return [day, he, r["TIE_NAME"], direction.get(r["DIRECTION"], r["DIRECTION"]),
                int(r["OPR_INTERVAL" if key.startswith("tie") else "INTERVAL_NUM"]), num(r["VALUE"])]
    way = r["RAMP_TYPE"] if key == "flex" else r["CURVE_DIRECTION"]
    return [day, he, r["SNAPSHOT_INDICATOR"], way, int(r["TEST_INDICATOR"]),
            r["TEST_STATUS"], num(r["INSUFFICIENCY_AMOUNT"])]


def pacific_now():
    return to_pacific(dt.datetime.now(dt.timezone.utc).replace(tzinfo=None))


_gate = threading.Lock()
_last_call = -1e9


def download(url):
    """One OASIS call at a time, spaced out, shared by the live refresh and past-day requests."""
    global _last_call
    with _gate:
        time.sleep(max(0, _last_call + SPACING_SECONDS - time.monotonic()))
        try:
            with urllib.request.urlopen(url, timeout=30) as resp:
                return resp.read()
        finally:
            _last_call = time.monotonic()


def fetch(key, query, first, days):
    stamp = lambda d: midnight_utc(d).strftime("%Y%m%dT%H:%M-0000")
    url = (f"https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&queryname={query}&baa_grp_id={BAA}"
           f"&startdatetime={stamp(first)}&enddatetime={stamp(first + dt.timedelta(days=days))}")
    z = zipfile.ZipFile(io.BytesIO(download(url)))
    name = z.namelist()[0]
    text = z.read(name).decode("utf-8-sig")
    if not name.lower().endswith(".csv"):
        msg = re.search(r"ERR_DESC>(.*?)<", text, re.S)
        raise RuntimeError("OASIS: " + (msg.group(1).strip() if msg else "no data returned"))
    rows = [parse(key, r) for r in csv.DictReader(io.StringIO(text))]
    if not rows:
        raise RuntimeError("OASIS returned an empty report")
    return rows


def load_previous():
    try:
        with open(OUT, encoding="utf-8") as f:
            data = json.loads(f.read().removeprefix("weimData(").rstrip().removesuffix(");"))
        if data["baa"] == BAA:
            return data["feeds"]
    except (OSError, ValueError, KeyError):
        pass
    return {}


def payload(feeds):
    return json.dumps({"baa": BAA, "written": int(time.time() * 1000), "cycle": CYCLE_SECONDS, "feeds": feeds},
                      separators=(",", ":"))


_history_lock = threading.Lock()


def past_day(day):
    """JavaScript for one past day. Kept on disk once the day is over and every report arrived."""
    path = os.path.join(HISTORY, day.isoformat() + ".js")
    with _history_lock:
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                text = f.read()
            if '"tie15"' in text:  # days kept before RTPD was added are pulled again
                return text
        print(time.strftime("%H:%M:%S"), f"pulling {day} for the page", flush=True)
        feeds = {}
        for key, query in FEEDS:
            pulled = int(time.time() * 1000)
            try:
                feeds[key] = {"pulled": pulled, "error": None, "rows": fetch(key, query, day, 1)}
            except Exception as e:
                feeds[key] = {"pulled": None, "error": str(e)[:300], "rows": []}
                print(f"  {key}: {e}", flush=True)
        text = f'weimDay("{day}",{payload(feeds)});\n'
        day_over = pacific_now() >= dt.datetime.combine(day, dt.time()) + 25 * HOUR
        if day_over and not any(f["error"] for f in feeds.values()):
            try:
                os.makedirs(HISTORY, exist_ok=True)
                with open(path + ".tmp", "w", encoding="utf-8") as f:
                    f.write(text)
                os.replace(path + ".tmp", path)
            except OSError as e:
                print(f"  could not keep {day}: {e}", flush=True)
        return text


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        m = re.fullmatch(r"/day/(\d{4}-\d\d-\d\d)\.js", self.path)
        try:
            day = dt.date.fromisoformat(m.group(1))
            assert 2014 <= day.year and day <= pacific_now().date()
        except (AttributeError, ValueError, AssertionError):
            return self.send_error(404)
        body = past_day(day).encode()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass  # the page was closed or moved on; the day is already kept

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # so a second updater fails to start instead of sharing the port


def save(feeds):
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("weimData(" + payload(feeds) + ");\n")
    for _ in range(20):  # the browser may be reading the file at this instant
        try:
            return os.replace(tmp, OUT)
        except PermissionError:
            time.sleep(0.25)
    print("  could not write weim_data.js; will try again at the next refresh")


def cycle(feeds):
    failed = 0
    for key, query in FEEDS:
        pulled = int(time.time() * 1000)
        try:
            feeds[key] = {"pulled": pulled, "error": None, "rows": fetch(key, query, pacific_now().date(), DAYS)}
        except Exception as e:  # keep the last good rows and their time; the page shows the error
            failed += 1
            old = feeds.get(key, {"pulled": None, "rows": []})
            feeds[key] = {**old, "error": str(e)[:300]}
            print(f"  {key}: {e}")
    save(feeds)
    print(time.strftime("%H:%M:%S"), "updated" if not failed else f"{failed} of {len(FEEDS)} reports failed", flush=True)
    return failed


def main():
    try:
        server = Server(("127.0.0.1", PORT), Handler)  # also keeps it to one updater at a time
    except OSError:
        sys.exit("The updater is already running in another window.")
    feeds = load_previous()
    if "--once" in sys.argv:
        sys.exit(1 if cycle(feeds) else 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"WEIM monitor updater: refreshing every {CYCLE_SECONDS} seconds. Leave this window open; close it to stop.", flush=True)
    while True:
        started = time.monotonic()
        try:
            cycle(feeds)
        except OSError as e:  # e.g. disk or network folder briefly unavailable
            print(f"  could not save: {e}", flush=True)
        time.sleep(max(5, CYCLE_SECONDS - (time.monotonic() - started)))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
