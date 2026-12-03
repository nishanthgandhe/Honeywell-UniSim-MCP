from types import SimpleNamespace

from unisimconnect_mcp.config import Settings
from unisimconnect_mcp.session import UniSimSession
from unisimconnect_mcp.workflows import StreamWorkflows


def make_workflows(monkeypatch, read_only=False):
    from unisimconnect_mcp import _private_api

    session = UniSimSession(Settings(read_only=read_only))
    session._case_path = "test.usc"
    class Usd:
        can_solve = False
        integrating = False
        solving = False
        simcase = SimpleNamespace(integrator=SimpleNamespace(is_integrating=lambda: False))

        def is_solving(self):
            return self.solving

        def solve_hold(self):
            self.can_solve = False

    session._usd = Usd()
    state = {"temperature_C": 30.0, "pressure_kPa": 100.0, "molar_flow_kgmole_h": 10.0}
    controls = {"editable": True, "fail_field": None, "fail_restore": False}

    class Condition:
        def __init__(self, usd, name, field):
            self.field = field

        def editable(self):
            return controls["editable"]

        def read(self):
            return state[self.field]

        def write(self, value):
            state[self.field] = value
            if controls["fail_field"] == self.field:
                controls["fail_field"] = None
                raise RuntimeError("injected write failure")
            if controls["fail_restore"] and value == 30:
                raise RuntimeError("injected restore failure")

    Condition.FIELDS = _private_api.StreamCondition.FIELDS
    monkeypatch.setattr(_private_api, "StreamCondition", Condition)
    session.list_objects = lambda kind: [{"name": "FEED", "type": "ProcessStream"}]
    session.get_stream = lambda name: {"name": name, **state, "mass_flow_kg_h": 100.0,
                                      "vapour_fraction": 1.0,
                                      "composition_mole_fraction": {"Methane": 1.0}}
    session.status_messages = lambda: ["raw solver diagnostic"]
    return StreamWorkflows(session), state, controls
