"""Read an Outdooractive FIT export locally. Requires fitdecode==0.11.0.

Run python tools/outdooractive_time.py t123_name.fit t123_name.gpx
Only the matching GPX digest, source ID and moving seconds need to leave this host.
"""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
from xml.etree import ElementTree

import fitdecode


def extract(fit, gpx):
    match = re.match(r"t([0-9]+)_", fit.name)
    if not match or not gpx.name.startswith(match[0]):
        raise ValueError("Outdooractive IDs differ")
    raw = gpx.read_bytes()
    times = [int(datetime.fromisoformat(p.findtext("{*}time")).timestamp())
             for p in ElementTree.fromstring(raw).iterfind(".//{*}trkpt")]
    records, timers = [], []
    with fitdecode.FitReader(str(fit), check_crc=fitdecode.CrcCheck.RAISE) as reader:
        for msg in reader:
            if not isinstance(msg, fitdecode.FitDataMessage):
                continue
            if msg.name == "record":
                records.append(int(msg.get_value("timestamp").timestamp()))
            elif msg.name == "session":
                timers.append(msg.get_value("total_timer_time"))
    if not times or records != times:
        raise ValueError("FIT and GPX timestamps differ")
    timer, = timers
    if not 0 <= timer <= times[-1] - times[0] + 1:
        raise ValueError("Invalid moving time")
    return dict(source_id=match[1], source_sha256=sha256(raw).hexdigest(), moving_time_s=round(timer))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fit", type=Path)
    parser.add_argument("gpx", type=Path)
    args = parser.parse_args()
    print(json.dumps(extract(args.fit, args.gpx)))
