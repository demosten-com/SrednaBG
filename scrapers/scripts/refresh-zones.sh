#!/usr/bin/env bash
#
# Full scrape -> scrapers/data/zones.json. This folder is a standalone model:
# nothing here updates the data the apps bundle.
#
# Run from anywhere:  bash scrapers/scripts/refresh-zones.sh
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
python3 -m src.output
