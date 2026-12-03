# Copyright (c) 2026 inovex GmbH
#
# SPDX-License-Identifier: Apache-2.0

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # _extensions/

# No sphinx-needs: the previews work without it.
extensions = ["link_preview"]
master_doc = "index"
exclude_patterns = ["_build"]
html_theme = "sphinx_rtd_theme"
numfig = True
