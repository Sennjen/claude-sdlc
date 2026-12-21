#!/bin/bash
set -euo pipefail
source "$(dirname "$0")/../lib/spec-quality.sh"
add_scenario 'Show each greeting on a new summary page and a detail page using the existing GET /greeting endpoint.' 'On both pages fetch GET /greeting when mounted. No other requests are necessary. Both pages share the same data.'
