"""Pin the behaviour of VIN/plate validation — the core of SportsCar DB.

A VIN that passes is_plausible_vin becomes the key that links a scraped listing
to a known car. If one of these tests fails, a change has altered which VINs
are matched; that must be a deliberate decision, not a refactor side effect.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import date

from validation import VIN_RE, is_plausible_vin, is_valid_first_registration_date, is_valid_registration_plate, vin_fits_make


class TestVin(unittest.TestCase):
    def test_accepts_real_vins(self):
        for vin in [
            "WBS11DM0108E8AG77",   # BMW, modern serial with letters
            "3MF13DM03R8E15622",   # BMW (US-built)
            "WUAZZZ8V2LA900174",   # Audi Sport
            "WDD2040771F408260",   # Mercedes
            "WP0ZZZ98ZGK194519",   # Porsche
            "wbs11dm0108e8ag77",   # case-insensitive
            "VAG46023117104748",   # Mercedes G-Class built in Graz, Austria
            "VAD46333817104512",   # Mercedes G-Class built in Graz, Austria
        ]:
            self.assertTrue(is_plausible_vin(vin), vin)

    def test_only_the_g_class_austrian_wmis_are_accepted(self):
        for vin in ("VAN46023117104748", "VAA46023117104748", "VAG4602311710XXXX"):
            self.assertFalse(is_plausible_vin(vin), vin)

    def test_rejects_fake_or_masked_vins(self):
        for vin in [
            None, "",
            "WBS11DM0108E8AG7",    # 16 chars
            "WBS11DM0108E8AG777",  # 18 chars
            " WBS11DM0108E8AG77",  # whitespace not stripped here
            "WBS11DM0I08E8AG77",   # I/O/Q never appear in VINs
            "WBS11DM0108E8XXXX",   # masked ending
            "JTDAF4E340A0XXXXX",   # masked ending
            "WBA81DP0109J85XXX",   # masked ending
            "12345678912345678",   # unknown manufacturer (WMI)
            "ZZZ11DM0108E8AG77",   # unknown manufacturer (WMI)
            "XXXXXXXXXXXXXXXXX",   # repeated characters
            "WBS11DM0108E8AGAA",   # must end in 2+ digits
            "WBA1111111111AB11",   # one character 7+ times
            "WBA85DP090N111111",   # made-up serial: six 1s (an X3 M40i ad, verified by mistake in 2026-09)
            "WDB4632741X000000",   # made-up serial: six 0s
            "JTDMF432101234567",   # made-up serial: a run of digits
            "WP0ZZZ987PPP12345",   # made-up serial: a run of digits
            "WBA85DP090N154321",   # made-up serial: a falling run
            "WBSTS010609B33333",   # made-up serial: five 3s (#871, an X3 M ad, 2026-12)
            "WP1AG2A53HLB00000",   # made-up serial: five 0s (#1580, a Macan ad)
            "WBSXH6XXXE1234566",   # a run of six digits near the end, XXX inside (#1623, an M4 ad)
            "WBA5U9C05L1234560",   # a run of six digits near the end
            "WDDXXX0771F326915",   # masked model code (#894, a C63 ad)
        ]:
            self.assertFalse(is_plausible_vin(vin), vin)

    def test_real_serials_near_the_new_rules_pass(self):
        for vin in [
            "WBA5U9C05LFH71291",   # an M340i in the database
            "WP1AG2A59JLB64769",   # a Macan in the database
            "WBS2U7C0XM7J18441",   # X in the check digit only
            "WBA5U9C05LF123450",   # a run of five digits, not six
            "WBA5U9C05LFH33331",   # four 3s, not five
        ]:
            self.assertTrue(is_plausible_vin(vin), vin)

    def test_vin_fits_make(self):
        self.assertFalse(vin_fits_make("WP0AA2A72JL100755", "Audi"))      # a Porsche 911 VIN in an R8 ad (#702)
        self.assertFalse(vin_fits_make("WDD2040771F408260", "BMW"))
        self.assertFalse(vin_fits_make("WBS11DM0108E8AG77", "Mercedes-Benz"))
        for vin, make in [("WP0ZZZ98ZGK194519", "Porsche"), ("TRUZZZ8J5B1900541", "Audi"),
                          ("WDD2040771F408260", "Mercedes-Benz"), ("VAG46023117104748", "Mercedes-Benz"),
                          ("WBS11DM0108E8AG77", "Alpina"), ("WAPB3B1037CL16052", "BMW"),
                          ("5UX83DP01N9J51111", "bmw"), ("JTDAF4E350A006707", "Toyota"),
                          ("JHMNA1H5XMC000123", "Honda"),            # a make not listed: no opinion
                          ("WBS11DM0108E8AG77", ""), ("", "Audi")]:
            self.assertTrue(vin_fits_make(vin, make), (vin, make))

    def test_vin_regex_finds_candidates_in_text(self):
        text = "Auto bezwypadkowe, VIN: WBS11DM0108E8AG77, serwis ASO. Tel 600600600"
        self.assertEqual(VIN_RE.findall(text), ["WBS11DM0108E8AG77"])
        self.assertEqual(VIN_RE.findall("XWBS11DM0108E8AG77"), [])  # 18 chars: no partial match


class TestPlate(unittest.TestCase):
    def test_accepts_plates(self):
        for plate in ["WA12345", "WA 12345", "wa-123.45", "KR1AB23", "PO5555A"]:
            self.assertTrue(is_valid_registration_plate(plate), plate)

    def test_rejects_plates(self):
        for plate in [
            None, "", 123, "WA1",       # missing / too short
            "WA1234567",                # too long
            "ŁÓD1234",                  # diacritics
            "ABCDEFG", "1234567",       # needs a letter and a digit
            "SALONPL1", "BRAK123", "XXX123",  # placeholder text
        ]:
            self.assertFalse(is_valid_registration_plate(plate), plate)


class TestSingleImplementation(unittest.TestCase):
    def test_app_and_scraper_share_validation(self):
        """Scrapers and the web app must use the same functions (see validation.py)."""
        import validation
        from webapp import helpers
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scrapers"))
        import base_scraper
        for mod in (helpers, base_scraper):
            self.assertIs(mod.is_plausible_vin, validation.is_plausible_vin)
            self.assertIs(mod.is_valid_registration_plate, validation.is_valid_registration_plate)
        self.assertIs(base_scraper.VIN_RE, validation.VIN_RE)


class TestFirstRegistrationDate(unittest.TestCase):
    TODAY = date(2026, 10, 14)

    def test_accepts_plausible_dates(self):
        for v in ["2016-05-01", "1980-01-01", "2026-10-14", " 2019-12-31 "]:
            self.assertTrue(is_valid_first_registration_date(v, self.TODAY), v)

    def test_rejects_future_old_and_malformed(self):
        for v in [None, "", "2026-10-15", "2031-01-01", "1979-12-31", "1900-01-01",
                  "2016-13-01", "01-05-2016", "2016/05/01", "abc", 2016]:
            self.assertFalse(is_valid_first_registration_date(v, self.TODAY), v)


class TestModelNamesAreNotPlates(unittest.TestCase):
    def test_rejects_model_names(self):
        for v in ["BMWm40i", "BMW M40i", "M40i X3", "xDrive20"]:
            self.assertFalse(is_valid_registration_plate(v), v)

    def test_real_plates_still_pass(self):
        for v in ["WX12345", "WW 488 GV", "KR-1AB23", "PZ4567K"]:
            self.assertTrue(is_valid_registration_plate(v), v)


if __name__ == "__main__":
    unittest.main()


class TestOtherMercedesChassis(unittest.TestCase):
    def check(self, vin, chassis):
        from validation import is_other_mercedes_chassis
        return is_other_mercedes_chassis(vin, chassis)

    def test_european_vin_names_the_chassis(self):
        self.assertFalse(self.check("WDD2120771A128406", "212"))
        self.assertTrue(self.check("WDD2120771A128406", "211"))
        self.assertTrue(self.check("WDB2200751A128406", "140"))

    def test_vin_of_another_make_is_ruled_out(self):
        self.assertTrue(self.check("WBY1Z21000V128406", "460"))
        self.assertFalse(self.check("VAG46023117104748", "460"))
        self.assertFalse(self.check("VAD46333817104512", "463"))
        self.assertTrue(self.check("VAD46333817104512", "211"))

    def test_unknown_chassis_is_never_ruled_out(self):
        self.assertFalse(self.check("WDDHF7HB0AA128406", "212"))   # US-spec, letters
        self.assertFalse(self.check(None, "212"))
        self.assertFalse(self.check("", "212"))


class TestDealerNewRule(unittest.TestCase):
    TODAY = date(2026, 10, 26)

    def check(self, *a, **kw):
        from validation import is_dealer_new
        return is_dealer_new(*a, on=self.TODAY, **kw)

    def test_new_low_km_car_is_dealer_stock(self):
        self.assertTrue(self.check(2026, 5000))
        self.assertTrue(self.check(2025, 19999, "2026-03-01"))

    def test_registration_date_beats_model_year(self):
        self.assertFalse(self.check(2026, 5000, "2025-10-25"))   # 366 days
        self.assertTrue(self.check(2025, 5000, "2025-10-27"))    # 364 days

    def test_year_only_older_than_current_is_kept(self):
        self.assertFalse(self.check(2025, 5000))

    def test_delivery_mileage_from_last_model_year_is_dealer_stock(self):
        self.assertTrue(self.check(2025, 5))
        self.assertTrue(self.check(2025, 999, "2025-01-10"))
        self.assertFalse(self.check(2025, 1000))
        self.assertFalse(self.check(2024, 5))      # older: a garaged car, not stock
        self.assertFalse(self.check(2000, 800))

    def test_high_mileage_or_unknown_is_kept(self):
        self.assertFalse(self.check(2026, 20000))
        self.assertFalse(self.check(2026, None))
        self.assertFalse(self.check(None, 5))


class TestNorthAmericanBmwVin(unittest.TestCase):
    def test_check_digit(self):
        from validation import has_check_digit
        self.assertTrue(has_check_digit("1M8GDM9AXKP042788"))     # the textbook example, X for 10
        self.assertTrue(has_check_digit("WBSJF0C56KB447619"))
        self.assertFalse(has_check_digit("WBSJF0C55KB447619"))
        self.assertFalse(has_check_digit("WBSJF0C56KB44761"))

    def test_only_a_bmw_with_a_check_digit_and_its_model_year(self):
        from validation import is_north_american_bmw_vin as na
        self.assertTrue(na("WBSJF0C56KB447619", 2019))            # M5 F90, US: K = 2019
        self.assertTrue(na("5UXTY9C07M9F31639", 2020))            # model year one ahead
        self.assertTrue(na("3MW53CM05N8C47114", 2022))
        self.assertFalse(na("WBSJF0C56KB447619", 2015))           # the year does not fit
        self.assertFalse(na("WBSJF01020G966173", 2018))           # European M5: "0" for the year
        self.assertFalse(na("WBA81FY080FT79816", 2024))
        self.assertFalse(na("WUAZZZ8V4J1903428", 2018))           # an Audi: European VINs carry both
        self.assertFalse(na("WBSJF0C56KB447619", None))
