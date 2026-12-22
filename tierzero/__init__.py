"""Tier Zero: an AI first-line IT support agent for a fictional company."""

import os

# onnxruntime reports usage to Microsoft by default. It reads this once, when it's imported, so it has to come first.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
