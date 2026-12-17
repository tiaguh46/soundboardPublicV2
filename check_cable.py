import sys

import sounddevice as sd

sys.exit(0 if any("VB-Audio Virtual Cable" in d["name"] for d in sd.query_devices()) else 1)
