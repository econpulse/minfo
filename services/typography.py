"""
Typografie-Regeln für geschützte Leerzeichen (U+00A0), übernommen aus LUKB Article-Editor.
Verhindert unschöne Zeilenumbrüche zwischen Zahlen, Währungen, Einheiten und Ordinalangaben.
"""

from __future__ import annotations

import functools
import re

_PREFIX_CURRENCY_RE = re.compile(
    r"(?<![A-Za-zÄÖÜäöüß0-9])"
    r"(CHF|EUR|USD|GBP|JPY|CNY|RMB|AUD|CAD|SEK|NOK|DKK|Fr\.|€|\$|£|¥)"
    r"[ \t]+(?=[+-−]?\d)"
)

_NUM_SYMBOL_UNIT_RE = re.compile(
    r"(?<=\d)[ \t]+(?=(?:%|‰|°[CF]?|€|\$|£|¥|₹|₿))"
)

_NUM_WORD_UNIT_RE = re.compile(
    r"(?<=\d)[ \t]+("
    r"(?:Mio|Mrd|Bio|Tsd|Std|Stk|St|Fr)\.(?![A-Za-zÄÖÜäöüß])"
    r"|"
    r"(?:CHF|EUR|USD|GBP|JPY|CNY|RMB|AUD|CAD|SEK|NOK|DKK|"
    r"TCHF|TEUR|TUSD|MCHF|MEUR|MUSD|"
    r"Mio|Mrd|Bio|Tsd|Bps|bps|Bp|BP|PP|"
    r"km/h|m/s|mph|km²|m²|cm²|mm²|km³|m³|cm³|mm³|"
    r"km|dm|cm|mm|µm|nm|ha|dl|cl|ml|µl|"
    r"kt|Mt|Gt|kg|mg|µg|oz|lbs|lb|"
    r"ms|µs|ns|sec|sek|min|"
    r"kWh|MWh|GWh|TWh|kW|MW|GW|TW|Wh|kJ|MJ|kHz|MHz|GHz|Hz|kV|mA|"
    r"Mbps|Gbps|kB|KB|MB|GB|TB|PB|mbar|hPa|bar|Pa|"
    r"m|l|g|t|s|h|W|J|V|A|K|Ω)"
    r"(?=$|[\s,;:.\-–—/)\]}»\"'!?])"
    r")"
)

_MAGNITUDE_CURRENCY_RE = re.compile(
    r"(?<![A-Za-zÄÖÜäöüß])(Mio\.?|Mrd\.?|Bio\.?|Tsd\.?)[ \t]+"
    r"(?=(?:CHF|EUR|USD|GBP|JPY|CNY|RMB|AUD|CAD|SEK|NOK|DKK)\b)"
)

_ORDINAL_PERIOD_RE = re.compile(
    r"(?<=\d\.)[ \t]+("
    r"(?:Quartal(?:s|e|en)?|Halbjahr(?:es|s|e|en)?|Semester(?:s)?|Trimester(?:s)?|"
    r"Jahrhundert(?:s|e|en)?|Jahrzehnt(?:s|e|en)?|Säule(?:n)?|"
    r"Januar|Jänner|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)"
    r"(?=$|[\s,;:.\-–—/)\]}»\"'!?])"
    r")"
)


@functools.lru_cache(maxsize=4096)
def bind_number_units(text: str) -> str:
    """
    Ersetzt reguläre Leerzeichen zwischen Zahlen und Einheiten (z. B. '10 %', '0.50 %',
    '100 CHF', 'CHF 100', '10 Mio. CHF', '20 °C', '3. Quartal') durch geschützte Leerzeichen (U+00A0),
    damit in Typst kein Zeilenumbruch zwischen Zahl und Einheit stattfindet.
    """
    if not text or (" " not in text and "\t" not in text):
        return text

    out = _PREFIX_CURRENCY_RE.sub("\\1\u00a0", text)
    out = _NUM_SYMBOL_UNIT_RE.sub("\u00a0", out)
    out = _NUM_WORD_UNIT_RE.sub("\u00a0\\1", out)
    out = _MAGNITUDE_CURRENCY_RE.sub("\\1\u00a0", out)
    out = _ORDINAL_PERIOD_RE.sub("\u00a0\\1", out)
    return out
