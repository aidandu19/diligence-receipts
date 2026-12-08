from receipts.corpus import DataRoom
from receipts.schema import Claim, DDQAnswer
from receipts.tools import Ledger, safe_eval
from receipts.verify import _sentences, check
from receipts.numbers import quantities
import pytest

ROOM = DataRoom("data_room/kestrel-ridge-fund-ii")


def ans(quote, sec, text="x", status="answered"):
    return DDQAnswer(status=status, answer=text, rationale="", claims=[Claim(statement="", section_id=sec, quote=quote)])


def test_checker_finds_exactly_the_planted_contradictions():
    found = set()
    for s in ROOM.citable():
        if s.id.endswith("#table"):
            continue
        for sent in _sentences(s.text):
            if quantities(sent):
                for c in check(ans(sent, s.id), ROOM, Ledger()).contradictions:
                    found.add(tuple(sorted(map(str, c["values"]))))
    assert found == {("1.25%", "1.50%"), ("Article 8", "Article 9"), ("13.1", "15.8"), ("38,900 tCO2e", "41,200 tCO2e")}


def test_paraphrased_quote_is_rejected():
    r = check(ans("the fee drops to 1.50% later", "01_ppm_summary#management-fee"), ROOM, Ledger())
    assert any(f.check == "quote_in_source" and not f.ok for f in r.findings)


def test_invented_number_is_rejected():
    r = check(ans("The Fund holds 11 portfolio investments.", "03_q3_2026_quarterly_report#portfolio",
                  text="The fund holds 11 investments worth $900 million."), ROOM, Ledger())
    assert any(f.check == "numbers_grounded" and not f.ok for f in r.findings)


def test_calculated_number_is_allowed():
    led = Ledger()
    led.add("calculate", "uncalled: 1200-732", 468.0)
    r = check(ans("Capital called to date is $732 million", "03_q3_2026_quarterly_report#capital-account-summary",
                  text="About $468 million remains uncalled."), ROOM, led)
    assert not r.hard_failures


def test_conflict_needs_two_documents():
    with pytest.raises(ValueError):
        ans("After the investment period the management fee is 1.50%", "01_ppm_summary#management-fee", status="conflict")


def test_calculator_refuses_code():
    assert safe_eval("(1200 - 732) / 1200") == pytest.approx(0.39)
    with pytest.raises(ValueError):
        safe_eval("__import__('os').system('ls')")
