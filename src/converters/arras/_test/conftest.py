"""Settings for the tests of `converters.arras`

The tests use no network: `arras.model.Model` does not install the
distribution of a module that no installed package provides
(`Model.module_installer` is `None` during each test). Tests of the RAW, EPC,
AUX, PY, and pandapower converters need `module pypower` (the `arras-pypower`
distribution), and those of the CYME converter `module powerflow` (the
`arras-powerflow` distribution), and those of the OpenSTEF converter
`module tape` (the `arras-tape` distribution); they are skipped when it is
not installed.

Every test starts with an empty class registry (`arras.oclass.Class.reset()`)
and no loaded modules (`arras.module.Module.reset()`): a module stays in
the module registry after its model is gone, and a power flow run would
otherwise call the solvers of the modules that earlier tests loaded.
"""

import os

import pytest

from arras.oclass import Class
from arras.module import Module
from arras.model import Model, module_entry_point

DATA = os.path.join(os.path.dirname(__file__), "data")
"""Folder of the test data"""

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
"""Repository root (docstring examples name files relative to it)"""

@pytest.fixture(autouse=True)
def no_module_installs(monkeypatch):
    """Turn off module installs and clear the class and module registries"""
    monkeypatch.setattr(Model, "module_installer", None)
    Class.reset()
    Module.reset()

@pytest.fixture
def pypower():
    """Skip a test when no installed package provides `module pypower`"""
    if module_entry_point("pypower") is None:
        pytest.skip("module pypower (arras-pypower) is not installed")

@pytest.fixture
def powerflow():
    """Skip a test when no installed package provides `module powerflow`"""
    if module_entry_point("powerflow") is None:
        pytest.skip("module powerflow (arras-powerflow) is not installed")

@pytest.fixture
def tape():
    """Skip a test when no installed package provides `module tape`"""
    if module_entry_point("tape") is None:
        pytest.skip("module tape (arras-tape) is not installed")

def data(name:str) -> str:
    """Path of a test data file"""
    return os.path.join(DATA, name)
