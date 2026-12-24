"""Der Container baut fehlende OSM-DBs selbst (OSM_AUTOBUILD=1): der Befehl muss build_db.py wirklich aufrufen."""
import os
import sys

import main


def test_build_cmd_ruft_build_db_auf():
    cmd = main._build_cmd("europe/liechtenstein")
    i = cmd.index(sys.executable)
    assert os.path.basename(cmd[i + 1]) == "build_db.py" and os.path.isfile(cmd[i + 1])
    assert cmd[i + 2] == main.region_file("europe/liechtenstein") and cmd[i + 3:] == ["europe/liechtenstein"]
