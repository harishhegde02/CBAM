"""Penalty exposure simulator (pure function)."""

import pytest

from app.config import settings
from app.modules.compliance.penalty import estimate_penalty


def test_authorised_penalty_and_certificates_still_owed():
    r = estimate_penalty(1000.0, 10.0, authorised=True, certificate_price_eur=80.0)
    assert r.label == "ESTIMATE"
    assert r.tco2_not_covered == pytest.approx(100.0)
    assert r.penalty_min_eur == r.penalty_max_eur == pytest.approx(100.0 * 100.0)
    assert r.certificates_still_owed == pytest.approx(100.0)
    assert r.still_owed_cost_eur == pytest.approx(100.0 * 80.0)
    assert r.total_min_eur == pytest.approx(10000.0 + 8000.0)
    assert r.exempt_from_surrender is False
    assert any("does not remove" in n for n in r.notes)


def test_inflation_index_scales_rate():
    r = estimate_penalty(1000.0, 10.0, inflation_index=1.1, certificate_price_eur=80.0)
    assert r.penalty_min_eur == pytest.approx(11000.0)


def test_authorised_full_non_surrender_still_owes_all_certificates():
    r = estimate_penalty(200.0, 100.0, authorised=True, certificate_price_eur=80.0)
    assert r.penalty_min_eur == pytest.approx(100.0 * 200.0)
    assert r.certificates_still_owed == pytest.approx(200.0)
    assert r.still_owed_cost_eur == pytest.approx(200.0 * 80.0)


@pytest.mark.parametrize("pct", [0.0, 10.0, 100.0])
def test_unauthorised_penalty_on_all_embedded_emissions_and_exempt(pct):
    r = estimate_penalty(200.0, pct, authorised=False, certificate_price_eur=80.0)
    assert r.rate_eur_per_t_min == settings.PENALTY_UNAUTHORISED_MIN_EUR_PER_T
    # Art. 26(2a): base is all embedded tCO2e of the year's imports, whatever share was surrendered
    assert r.tco2_not_covered == pytest.approx(200.0)
    assert r.penalty_min_eur == pytest.approx(300.0 * 200.0)
    assert r.penalty_max_eur == pytest.approx(500.0 * 200.0)
    # paying it exempts from declaration and surrender: nothing is still owed
    assert r.exempt_from_surrender is True
    assert r.certificates_still_owed is None and r.still_owed_cost_eur is None
    assert r.total_min_eur == r.penalty_min_eur and r.total_max_eur == r.penalty_max_eur
    assert any("exempts the importer" in n for n in r.notes)
    assert not any("does not remove" in n for n in r.notes)


def test_full_surrender_has_no_penalty():
    r = estimate_penalty(500.0, 0.0)
    assert r.penalty_min_eur == 0.0 and r.still_owed_cost_eur == 0.0


def test_default_price_is_latest_published():
    assert estimate_penalty(10.0, 100.0).certificate_price_eur == 82.32


@pytest.mark.parametrize("due,pct", [(-1.0, 10.0), (10.0, -1.0), (10.0, 101.0)])
def test_invalid_inputs(due, pct):
    with pytest.raises(ValueError):
        estimate_penalty(due, pct)
