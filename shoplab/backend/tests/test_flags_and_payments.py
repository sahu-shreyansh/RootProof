import pytest
from conftest import flags_client, payments_http
from shoplab.flags.registry import FLAGS, Flag
from shoplab.payments.main import config_from_env


def test_flag_changes_the_next_request(api):
    assert api.get("/storefront").json() == {"notice": None}
    assert flags_client.put("/flags/B000", json={"enabled": True}).status_code == 200
    assert api.get("/storefront").json() == {"notice": "Free delivery this week"}
    flags_client.post("/flags/reset")
    assert api.get("/storefront").json() == {"notice": None}


def test_flag_for_a_bug_that_is_not_planted_cannot_be_switched_on(monkeypatch):
    monkeypatch.setitem(FLAGS, "B900", Flag("B900", "Example", False))
    assert flags_client.put("/flags/B900", json={"enabled": True}).status_code == 409


def test_unknown_flag():
    assert flags_client.get("/flags/B999").status_code == 404


def test_payments_mode_from_environment(monkeypatch):
    monkeypatch.setenv("PAYMENTS_MODE", "timeout")
    monkeypatch.setenv("PAYMENTS_DELAY_MS", "250")
    assert (config_from_env().mode, config_from_env().delay_ms) == ("timeout", 250)


@pytest.mark.parametrize("body", [{"mode": "explode"}, {"delay_ms": -1}])
def test_payments_config_rejects_bad_values(body):
    assert payments_http.client.put("/config", json=body).status_code == 422
