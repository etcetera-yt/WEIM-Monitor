# WEIM RSE Monitor

A web page that tracks the Western Energy Imbalance Market (WEIM) Resource Sufficiency Evaluation (RSE) for one balancing authority (BAA GWA by default). It refreshes itself while the updater runs.

It shows the same results as the `WEIM_RSE_Monitor.xlsx` workbook without running Excel or Power Query:

- **The answer first:** a band across the top turns green when the current and later hours pass and red when one fails, with the tightest margin for each hour. It also shows import, export and net transfers for both ties combined, against their limits, for RTD and RTPD. It goes grey if the updater stops, so an old answer is never shown as current.
- **RSE tests:** flex ramp up and down and capacity up and down, by hour ending. Each test shows PASS or FAIL, the latest snapshot (T40, T55 or T75), and the margin in MW. Margins below a threshold you set are flagged as thin.
- **Tie transfers against limits:** GLWND1 (Glacier Wind) and MATL.NWMT. RTD (5-minute) and RTPD (15-minute) are shown side by side, each tie on its own or both combined. Buttons above the charts show RTD, RTPD or both. Each chart shows the latest value beside each line.
- **Every interval:** open the RTD or RTPD values under the charts for transfer, limit and headroom at each 5- or 15-minute interval, grouped by hour.
- **Ties by hour:** peak transfer, lowest limit and headroom for each tie, direction and market.

You can show today, tomorrow, any past date, or a rolling view of the past 10 hours and the next 5. The page has light and dark modes.

## Running it

Requirements: Windows and [Python](https://www.python.org/downloads/) 3.9 or later. The updater uses only Python's standard library, so there is nothing to install.

1. Download or clone this repository.
2. Double-click `Start_Monitor.bat`. It opens the page in your browser and starts the updater in a console window.
3. Leave the console window open. The first pull takes about 40 seconds. Close the window to stop the updates.

The page works straight from disk (`file://`), so no web server is needed. Only one updater runs at a time: if you start a second one, it says so and exits.

On other systems, run `python update_data.py` in this folder and open `WEIM_RSE_Monitor.html`. Run `python update_data.py --once` to pull once and exit.

## How it works

CAISO OASIS does not allow browser requests from other sites, so the page cannot call it directly. Instead:

1. `update_data.py` pulls the reports from the [OASIS API](https://oasis.caiso.com) every 170 seconds and writes them to `weim_data.js`. Calls are spaced 6 seconds apart, as OASIS requires.
2. `WEIM_RSE_Monitor.html` reloads `weim_data.js` every 10 seconds and redraws when the data changes. If a report fails, the page keeps the last good data and shows the error. If the updater stops, the page shows a warning.
3. For a past date, the page asks the updater (on `127.0.0.1:47613`, local only) to pull that day. Once a day has ended, it is saved in `history/` and later opened from there.

### OASIS reports

| Data | Report (`queryname`) | Version | Market |
|---|---|---|---|
| Flex ramp test | `ENE_EIM_FLEX_RAMP_INPUT` | 15 | RTM, all snapshots |
| Capacity test | `WEIM_RSE_CAPACITY_TEST` | 15 | RTM, all snapshots |
| Tie transfers | `ENE_EIM_TRANSFER_TIE` | 4 | RTD and RTPD |
| Tie limits | `ENE_EIM_TRANSFER_LIMITS_TIE` | 5 | RTD and RTPD |

### Rules, as in the workbook

- A test's status comes from its latest snapshot: T40 (final) if published, otherwise T55, otherwise T75. The hour fails if any 15-minute sub-test in that snapshot fails.
- Margin is the spare MW on the hour's tightest sub-test, the negative of the largest insufficiency.
- Hourly tie values use the peak transfer and the lowest limit in the hour. Headroom is that limit minus that transfer.
- Hours are counted as hour ending in Pacific time. Clock-change days have 23 or 25 hours.
- RTPD publishes ahead of real time, so its latest value is often later than now. The chart title says so when it is.

## Settings

At the top of `update_data.py`:

| Setting | Default | Meaning |
|---|---|---|
| `BAA` | `"GWA"` | Balancing authority to pull |
| `DAYS` | `2` | Days pulled each time: today and tomorrow |
| `CYCLE_SECONDS` | `170` | Time between pulls, start to start |
| `SPACING_SECONDS` | `6` | Gap between OASIS calls |
| `PORT` | `47613` | Local port for past days. Must match `PORT` in the HTML |

The ties shown are set in `TIES` in the HTML. The thin-margin threshold is set on the page itself and saved in your browser.

## Files

| File | Purpose |
|---|---|
| `WEIM_RSE_Monitor.html` | The page |
| `update_data.py` | Pulls OASIS data and serves past days |
| `Start_Monitor.bat` | Opens the page and starts the updater |
| `weim_data.js`, `history/` | Written by the updater; not stored in git |

Data source: [CAISO OASIS](https://oasis.caiso.com). This project is not affiliated with CAISO.
