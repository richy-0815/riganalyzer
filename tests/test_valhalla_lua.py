"""Karten-Fix (0.81.0): Valhallas graph.lua soll maxweightrating als Gewichtsgrenze mitnehmen (werkzeuge/valhalla_lua.py)."""

import importlib.util
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("valhalla_lua", os.path.join(HERE, "..", "werkzeuge", "valhalla_lua.py"))
valhalla_lua = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(valhalla_lua)

LINE = '  kv["maxweight"] = normalize_weight(kv["maxweight"])'
SRC = f'  kv["maxlength"] = normalize_measurement(kv["maxlength"])\n{LINE}\n  kv["maxaxleload"] = normalize_weight(kv["maxaxleload"])\n'


def test_patch_nimmt_maxweightrating_mit():
    out = valhalla_lua.patch(SRC)
    assert LINE in out
    assert '  local rw = normalize_weight(kv["maxweightrating"])\n' in out
    assert '  if rw and (not kv["maxweight"] or rw < kv["maxweight"]) then kv["maxweight"] = rw end\n' in out
    assert out.startswith('  kv["maxlength"]') and out.endswith('kv["maxaxleload"] = normalize_weight(kv["maxaxleload"])\n')
    assert out.index("local rw") > out.index(LINE) and out.index("local rw") < out.index("maxaxleload")


def test_patch_ohne_zeile_bricht_ab():
    with pytest.raises(ValueError):
        valhalla_lua.patch('kv["maxlength"] = 1\n')


def test_patch_doppelte_zeile_bricht_ab():
    with pytest.raises(ValueError):
        valhalla_lua.patch(SRC + LINE + "\n")
