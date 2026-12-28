"""Rule 7. The immutable scale of each stored code, shared by entry and display."""

import re
from types import MappingProxyType

from app.refusals import ACQUISITION_RULES
from app.schemas.money import Amount
from app.services.records import _invalid
from app.services.tenant_settings import REFERENCE_CURRENCY_RE

# ISO 4217 List One, 2026-09-17, numeric minor units only. Append new codes.
# Changing a scale in place would change history (docs/schema.md, Money).
_DIGITS = MappingProxyType(
    {
        code: places
        for places, codes in (
            (0, "BIF CLP DJF GNF ISK JPY KMF KRW PYG RWF UGX UYI VND VUV XAF XOF XPF"),
            (
                2,
                """AED AFN ALL AMD AOA ARS AUD AWG AZN BAM BBD BDT BMD BND BOB BOV BRL BSD BTN BWP
            BYN BZD CAD CDF CHE CHF CHW CNY COP COU CRC CUP CVE CZK DKK DOP DZD EGP ERN ETB EUR
            FJD FKP GBP GEL GHS GIP GMD GTQ GYD HKD HNL HTG HUF IDR ILS INR IRR JMD KES KGS
            KHR KPW KYD KZT LAK LBP LKR LRD LSL MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK
            MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD PAB PEN PGK PHP PKR PLN QAR RON RSD RUB
            SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TOP TRY
            TTD TWD TZS UAH USD USN UYU UZS VED VES WST XAD XCD XCG YER ZAR ZMW ZWG""",
            ),
            (3, "BHD IQD JOD KWD LYD OMR TND"),
            (4, "CLF UYW"),
        )
        for code in codes.split()
    }
)


def supported(code: str | None) -> bool:
    """Whether an amount can be entered in this code: the scale table lists it."""
    return code is not None and code in _DIGITS


def currency(value: str | None, field: str = "currency") -> str:
    if not value or not REFERENCE_CURRENCY_RE.fullmatch(value) or value.upper() not in _DIGITS:
        _invalid(field, ACQUISITION_RULES["currency"])
    return value.upper()


def parse(value: str | None, code: str, field: str) -> int | None:
    if value is None:
        return None
    places = _DIGITS[code]
    whole, _, fraction = value.partition(".")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value) or len(fraction) > places:
        _invalid(field, ACQUISITION_RULES["decimal"])
    digits = (whole + fraction.ljust(places, "0")).lstrip("0") or "0"
    if len(digits) > 19 or int(digits) > 2**63 - 1:
        _invalid(field, ACQUISITION_RULES["range"])
    return int(digits)


def render(minor: int | None, code: str) -> str | None:
    if minor is None:
        return None
    places = _DIGITS[currency(code)]
    digits = str(minor).zfill(places + 1)
    return digits[:-places] + "." + digits[-places:] if places else digits


def amount(minor: int, code: str) -> Amount:
    return Amount(currency=code, amount_minor=minor, amount=render(minor, code))
