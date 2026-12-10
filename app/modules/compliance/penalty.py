"""Penalty exposure simulator (Priority 3, feature 4). ESTIMATE.

Authorised declarant that does not surrender enough certificates:
    tCO2e not covered = certificates due x % not surrendered
    penalty           = EUR 100 x inflation index x tCO2e not covered
Paying the penalty does NOT remove the obligation: the missing certificates
are still owed and must still be bought at the certificate price.

Import without authorisation (Art. 26(2a) of Reg. 2023/956 as amended by
Reg. 2025/2083): EUR 300-500 x index per tCO2e of ALL embedded emissions of
that year's imports, whatever share was surrendered. Paying it exempts the
importer from the declaration and certificate surrender for those imports, so
no certificates are "still owed" in this case. Verify against EUR-Lex.
All rates are in app/config.py.
"""

from typing import Optional

from app.config import settings
from app.modules.insights.cost import DEFAULT_PRICE
from app.schemas.compliance import PenaltyEstimate

DISCLAIMER = ("ESTIMATE ONLY. Penalties are set by the competent authority of the Member State. Rates come from "
              "Reg. (EU) 2023/956 Art. 26 as amended by Reg. (EU) 2025/2083; the unauthorised-import range must be "
              "verified against the current text.")


def estimate_penalty(certificates_due: float, pct_not_surrendered: float, authorised: bool = True,
                     certificate_price_eur: Optional[float] = None,
                     inflation_index: Optional[float] = None) -> PenaltyEstimate:
    if certificates_due < 0:
        raise ValueError("Certificates due cannot be negative.")
    if not 0 <= pct_not_surrendered <= 100:
        raise ValueError("The share not surrendered must be between 0 and 100 %.")
    index = settings.PENALTY_INFLATION_INDEX if inflation_index is None else inflation_index
    price = DEFAULT_PRICE["eur_per_tco2"] if certificate_price_eur is None else certificate_price_eur

    if authorised:
        not_covered = certificates_due * pct_not_surrendered / 100.0
        rate_min = rate_max = settings.PENALTY_AUTHORISED_EUR_PER_T * index
        penalty_min, penalty_max = rate_min * not_covered, rate_max * not_covered
        owed: Optional[float] = not_covered
        owed_cost: Optional[float] = not_covered * price
        notes = [
            f"EUR {settings.PENALTY_AUTHORISED_EUR_PER_T:g}/tCO2e x index {index:g} on the tCO2e not covered.",
            "Paying the penalty does not remove the obligation to surrender the missing certificates.",
        ]
    else:
        # Art. 26(2a): the base is all embedded emissions of the year's imports; % surrendered does not apply.
        not_covered = certificates_due
        rate_min = settings.PENALTY_UNAUTHORISED_MIN_EUR_PER_T * index
        rate_max = settings.PENALTY_UNAUTHORISED_MAX_EUR_PER_T * index
        penalty_min, penalty_max = rate_min * certificates_due, rate_max * certificates_due
        owed = owed_cost = None
        notes = [
            "Import without authorisation: EUR "
            f"{settings.PENALTY_UNAUTHORISED_MIN_EUR_PER_T:g}-{settings.PENALTY_UNAUTHORISED_MAX_EUR_PER_T:g}"
            f"/tCO2e x index {index:g} on ALL embedded emissions of that year's imports; the share not "
            "surrendered does not change it.",
            "Paying this penalty exempts the importer from the CBAM declaration and certificate surrender for "
            "those imports, so no certificates are still owed (Art. 26(2a); verify against EUR-Lex).",
        ]

    return PenaltyEstimate(
        authorised=authorised, certificates_due=certificates_due, pct_not_surrendered=pct_not_surrendered,
        tco2_not_covered=not_covered, rate_eur_per_t_min=rate_min, rate_eur_per_t_max=rate_max,
        inflation_index=index, penalty_min_eur=penalty_min, penalty_max_eur=penalty_max,
        exempt_from_surrender=not authorised,
        certificates_still_owed=owed, certificate_price_eur=price, still_owed_cost_eur=owed_cost,
        total_min_eur=penalty_min + (owed_cost or 0.0), total_max_eur=penalty_max + (owed_cost or 0.0),
        notes=notes, disclaimer=DISCLAIMER,
    )
