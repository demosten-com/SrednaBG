# Former zone-data pipeline (frozen)

This folder is **no longer used**. It is the pipeline that produced SrednaBG's
zone data until December 2026, kept as a working model for anyone who wants to
build their own: scraping, matching the same section across sources, repairing
geometry, and refusing to publish anything the apps cannot read.

The live pipeline is separate and private, to prevent countermeasures against a
free tool.

## Running it

It is self-contained: copy the folder anywhere. Python 3.11 or newer.

```bash
cd scrapers
python3 -m venv venv && source venv/bin/activate
pip install -r requirements-dev.txt
python -m src.output      # writes data/zones.json
python -m pytest
```

As of 2026-12-19 that gives 84 zones, with coordinates, speed limits per vehicle
type, names in Bulgarian and Latin letters, and the line of each section.

- It reads BG TOLL's question-and-answer page and BG TOLL's public map. Two more
  sources are switched off in `run_pipeline()`: TollTracker, which closed its
  data in December 2026, and OpenStreetMap, which has no such zones for Bulgaria.
  Their code and tests stay as examples, and `run_pipeline()` shows where to plug
  in a source of your own.
- It will stop working when one of those pages changes. It then refuses to write
  rather than write something incomplete.
- `contracts/` and `data/zones.json` here are snapshots. The ones SrednaBG uses
  are [`/contracts`](../contracts) and
  [`/backend/data/zones.json`](../backend/data/zones.json).

Please don't send changes to this folder. Fork it instead.
