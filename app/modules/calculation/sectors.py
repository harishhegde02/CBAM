"""Supported product profiles for screening embedded emissions from attributed records."""
from dataclasses import asdict, dataclass
from math import isfinite


@dataclass(frozen=True)
class Component:
    key: str
    label: str
    guidance: str
    unit: str = "tCO2e"


DIRECT = Component("direct", "Fuel and process CO₂", "Enter emissions attributable to this product for the reporting period.")
INDIRECT = Component("indirect", "Electricity-related emissions", "Enter attributed indirect emissions using the applicable electricity factor.")
PRECURSOR = Component("precursor", "Embedded emissions of relevant precursors", "Use the quantity consumed and supplier intensity. Document why if zero.")
PFC = Component("pfc", "Perfluorocarbon emissions", "Enter attributed PFC emissions already converted to CO₂ equivalent. Document why if zero.")
N2O = Component("n2o", "Nitrous oxide emissions", "Enter attributed N₂O emissions already converted to CO₂ equivalent. Document why if zero.")
POWER = Component("power_factor", "Applicable electricity default factor", "Reference the published factor for the origin and reporting period.", "tCO2e/MWh")


@dataclass(frozen=True)
class Profile:
    name: str
    products: dict[str, str]
    unit: str
    components: tuple[Component, ...]


PROFILES = {
    "steel": Profile("Iron and steel", {"73181582": "Steel screws and bolts", "73181600": "Iron or steel nuts"}, "t", (DIRECT, PRECURSOR)),
    "aluminium": Profile("Aluminium", {"76011000": "Unwrought, non-alloy aluminium"}, "t", (DIRECT, PFC, PRECURSOR)),
    "cement": Profile("Cement", {"25231000": "Cement clinker", "25232900": "Other Portland cement"}, "t", (DIRECT, INDIRECT, PRECURSOR)),
    "fertilisers": Profile("Fertilisers", {"28080000": "Nitric acid and sulphonitric acids", "31021019": "Urea (CN 3102 10 19)"}, "t", (DIRECT, N2O, INDIRECT, PRECURSOR)),
    "electricity": Profile("Electricity", {"27160000": "Electrical energy"}, "MWh", (POWER,)),
    "hydrogen": Profile("Hydrogen", {"28041000": "Hydrogen"}, "t", (DIRECT, PRECURSOR)),
}


def catalog():
    return {key: asdict(profile) for key, profile in PROFILES.items()}


def calculate(sector, cn_code, quantity, records):
    profile = PROFILES.get(sector)
    if not profile or cn_code not in profile.products:
        raise ValueError("Select a supported product from this sector.")
    if not isfinite(quantity) or quantity <= 0:
        raise ValueError("Enter a positive output quantity.")
    if set(records) != {c.key for c in profile.components}:
        raise ValueError("Supply each applicable component and its evidence.")
    contributions = {}
    for component in profile.components:
        amount, evidence = records[component.key]
        if not isfinite(amount) or amount < 0 or not evidence.strip():
            raise ValueError(f"Enter a non-negative value and evidence for {component.label}.")
        contributions[component.key] = amount * quantity if component == POWER else amount
    total = sum(contributions.values())
    intensity = total / quantity
    if not isfinite(total) or not isfinite(intensity):
        raise ValueError("Result exceeds the supported numeric range.")
    return {"contributions": contributions, "total_tco2e": total, "intensity": intensity,
            "intensity_unit": f"tCO2e/{profile.unit}", "quantity_unit": profile.unit}
