"""Product-specific assessment contracts, including persistence and invalid inputs."""
import unittest

from app.modules.calculation.sectors import PROFILES, calculate


class SectorCalculations(unittest.TestCase):
    def test_supported_profiles(self):
        expected = {
            "steel": {"direct", "precursor"},
            "aluminium": {"direct", "pfc", "precursor"},
            "cement": {"direct", "indirect", "precursor"},
            "fertilisers": {"direct", "n2o", "indirect", "precursor"},
            "hydrogen": {"direct", "precursor"},
            "electricity": {"power_factor"},
        }
        self.assertEqual(set(expected), set(PROFILES))
        for sector, keys in expected.items():
            for code in PROFILES[sector].products:
                with self.subTest(sector=sector, code=code):
                    result = calculate(sector, code, 10, {k: (0.5, "Reference A") for k in keys})
                    total = 5 if sector == "electricity" else 0.5 * len(keys)
                    self.assertEqual(result["total_tco2e"], total)
                    self.assertEqual(result["intensity"], total / 10)
                    self.assertEqual(result["quantity_unit"], "MWh" if sector == "electricity" else "t")

    def test_invalid_inputs(self):
        for code, quantity, records in [
            ("73181582", 10, {"power_factor": (1, "source")}),
            ("27160000", 10, {}),
            ("27160000", 0, {"power_factor": (1, "source")}),
            ("27160000", 10, {"power_factor": (1, " ")}),
            ("27160000", 10, {"power_factor": (-1, "source")}),
            ("27160000", 10, {"power_factor": (float("nan"), "source")}),
        ]:
            with self.subTest(code=code, quantity=quantity, records=records), self.assertRaises(ValueError):
                calculate("electricity", code, quantity, records)


def test_saved_sector_assessment(api):
    payload = {"installation": "Generator A", "sector": "electricity", "cn_code": "27160000",
               "start": "2026-01-01", "end": "2026-12-31", "quantity": 100,
               "records": {"power_factor": {"value": 0.4, "evidence": "Factor reference A"}}}
    response = api.post("/api/v1/sector-assessments", json=payload)
    assert response.status_code == 201
    report = response.json()
    assert report["result"]["total_tco2e"] == 40
    assert api.get(f"/api/v1/sector-assessments/{report['id']}").json() == report
    assert api.post("/api/v1/sector-assessments", json={**payload, "end": "2025-01-01"}).status_code == 422

def test_sector_activity_record(api):
    payload = {"installation": "Clinker plant", "sector": "cement", "cn_code": "25231000",
               "start": "2026-01-01", "end": "2026-12-31", "quantity": 20,
               "records": {"direct": {"value": 10, "evidence": "Production log"},
                           "indirect": {"quantity": 5, "quantity_unit": "MWh", "factor_per_unit": 0.4,
                                        "evidence": "Meter and grid factor"},
                           "precursor": {"value": 0, "evidence": "No relevant precursor for this route"}}}
    response = api.post("/api/v1/sector-assessments", json=payload)
    assert response.status_code == 201
    assert response.json()["result"]["intensity"] == 0.6
    assert response.json()["inputs"]["records"]["indirect"]["quantity_unit"] == "MWh"

def test_sector_passport_series_and_review(api):
    for sector, profile in PROFILES.items():
        code = next(iter(profile.products))
        payload = {"installation": "Test installation", "sector": sector, "cn_code": code,
                   "start": "2026-01-01", "end": "2026-12-31", "quantity": 10,
                   "records": {c.key: {"value": 0.4, "evidence": "Plant record"} for c in profile.components}}
        first = api.post("/api/v1/sector-assessments", json=payload).json()["id"]
        url = f"/api/v1/sector-assessments/{first}/passport"
        assert api.get(url).json()["status"] == "Draft"
        review = {"actor": "Reviewer", "role": "exporter", "to": "User-Confirmed", "extra_fields": {}}
        assert api.post(url + "/transition", json=review).status_code == 409
        review["extra_fields"] = {"declaration": True}
        assert api.post(url + "/transition", json=review).json()["status"] == "User-Confirmed"
        assert api.post(url + "/transition", json=review).status_code == 409
        review.update(role="reviewer", to="Expert-Reviewed", note="Checked records",
                      extra_fields={"reviewer_name": "Reviewer", "organisation": "Plant"})
        assert api.post(url + "/transition", json=review).status_code == 200
        review.update(role="verifier", to="Externally Verified", extra_fields={
            "verifier_body": "Example", "accreditation_ref": "A", "statement_ref": "B", "date": "2027-01-02"})
        assert api.post(url + "/transition", json=review).json()["verifier_details"]["statement_ref"] == "B"
        second = api.post("/api/v1/sector-assessments", json={**payload, "quantity": 20}).json()["id"]
        new = api.get(f"/api/v1/sector-assessments/{second}/passport").json()
        assert new["versions"] == [first, second]
        assert new["status"] == "Draft" and new["history"] == []
        old = api.get(url).json()
        assert len(old["history"]) == 3 and old["input_hash"] != new["input_hash"]
    assert len(api.get("/api/v1/sector-assessments?installation=Test%20installation").json()) == 12
    assert api.get("/api/v1/sector-assessments/999999/passport").status_code == 404
