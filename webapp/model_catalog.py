"""Model generations shown in /models analytics and used by scripts (e.g. CEPiK sync).

Each entry is one generation of one model: "family" is the model (M3), "gen" the generation (E46).
Its "where" is a SQL condition on the `vehicles v` alias.
"""
import re

G_BASE = "v.make = 'Mercedes-Benz' AND v.variant = 'W460 / W461 / W463'"   # see the G-Class entries

STANDARD_MODELS = [
    {
        "id": "audi_r8_v8",
        "family": "R8",
        "gen": "Type 42 V8",
        "name": "Audi R8 V8 (Type 42)",
        "make": "Audi",
        "model": "R8",
        "variant": "Type 42 V8",
        "years": "2007–2015",
        "engine": "4.2L V8 FSI · 420-430 HP · Quattro",
        "where": "v.make = 'Audi' AND v.model = 'R8' AND (v.variant LIKE '%V8%' OR v.power_hp < 500) AND NOT (substr(v.vin, 7, 2) = 'FX' OR (substr(v.vin, 7, 2) NOT IN ('42', 'FG') AND COALESCE(v.year, 0) >= 2016))"
    },
    # The R8's generation is in the VIN (…ZZZ42… or …AFG… a Type 42, …FX… a 4S); without one,
    # from 2016 a 4S. The 4S came only with the V10.
    {
        "id": "audi_r8_42_v10",
        "family": "R8",
        "gen": "Type 42 V10",
        "name": "Audi R8 V10 (Type 42)",
        "make": "Audi",
        "model": "R8",
        "variant": "Type 42 V10",
        "years": "2009–2015",
        "engine": "5.2L V10 FSI · 525-550 HP · Quattro",
        "where": "v.make = 'Audi' AND v.model = 'R8' AND (v.variant LIKE '%V10%' OR v.power_hp >= 500) AND NOT (substr(v.vin, 7, 2) = 'FX' OR (substr(v.vin, 7, 2) NOT IN ('42', 'FG') AND COALESCE(v.year, 0) >= 2016))"
    },
    {
        "id": "audi_r8_4s",
        "family": "R8",
        "gen": "4S",
        "name": "Audi R8 (4S)",
        "make": "Audi",
        "model": "R8",
        "variant": "4S V10",
        "years": "2015–2023",
        "engine": "5.2L V10 FSI · 540-620 HP · Quattro / RWD",
        "where": "v.make = 'Audi' AND v.model = 'R8' AND (substr(v.vin, 7, 2) = 'FX' OR (substr(v.vin, 7, 2) NOT IN ('42', 'FG') AND COALESCE(v.year, 0) >= 2016))"
    },
    {
        "id": "rs3_8v",
        "family": "RS3",
        "gen": "8V",
        "name": "Audi RS3 (8V)",
        "make": "Audi",
        "model": "RS3",
        "variant": "8V",
        "years": "2015–2020",
        "engine": "2.5L TFSI · 367-400 HP · Quattro",
        "where": "v.make = 'Audi' AND (v.model = 'RS3' OR v.variant LIKE '%8V%')"
    },
    {
        "id": "rs4_b85",
        "family": "RS4",
        "gen": "B8.5",
        "name": "Audi RS4 B8.5 Avant",
        "make": "Audi",
        "model": "RS4",
        "variant": "B8.5 Avant",
        "years": "2013–2015",
        "engine": "4.2L V8 FSI · 450 HP · Quattro",
        "where": "v.make = 'Audi' AND v.model = 'RS4' AND (v.variant LIKE '%B8%' OR (v.year >= 2012 AND v.year <= 2016)) AND (v.variant NOT LIKE '%B9%' AND (v.year <= 2016 OR v.year IS NULL))"
    },
    {
        "id": "rs4_b9",
        "family": "RS4",
        "gen": "B9",
        "name": "Audi RS4 B9 Avant",
        "make": "Audi",
        "model": "RS4",
        "variant": "B9 Avant",
        "years": "2017–2024",
        "engine": "2.9L V6 Biturbo · 450 HP · Quattro",
        "where": "v.make = 'Audi' AND v.model = 'RS4' AND (v.variant LIKE '%B9%' OR (v.year >= 2017 AND v.year <= 2024)) AND (v.variant NOT LIKE '%B8%' AND (v.year >= 2017 OR v.year IS NULL))"
    },
    {
        "id": "ttrs_8j",
        "family": "TT RS",
        "gen": "8J",
        "name": "Audi TT RS (8J)",
        "make": "Audi",
        "model": "TT",
        "variant": "TT RS 8J",
        "years": "2009–2014",
        "engine": "2.5L TFSI · 340-360 HP · Quattro",
        "where": "v.make = 'Audi' AND (v.model = 'TT RS' OR (v.model = 'TT' AND (v.variant LIKE '%RS%' OR v.power_hp >= 340))) AND COALESCE(v.year, 0) <= 2014"
    },
    {
        "id": "ttrs_8s",
        "family": "TT RS",
        "gen": "8S",
        "name": "Audi TT RS (8S)",
        "make": "Audi",
        "model": "TT",
        "variant": "TT RS 8S",
        "years": "2016–2023",
        "engine": "2.5L TFSI · 400 HP · Quattro",
        "where": "v.make = 'Audi' AND (v.model = 'TT RS' OR (v.model = 'TT' AND (v.variant LIKE '%RS%' OR v.power_hp >= 340))) AND v.year >= 2015"
    },
    {
        "id": "bmw_135i_e82",
        "family": "135i",
        "gen": "E82 / E88",
        "name": "BMW 135i (E82/E88)",
        "make": "BMW",
        "model": "Seria 1",
        "variant": "135i E82/E88",
        "years": "2007–2013",
        "engine": "3.0L Turbo N54/N55 · 306 HP · RWD",
        "where": "v.make = 'BMW' AND (v.model = 'Seria 1' OR v.model = '135i') AND (v.variant LIKE '%135i%' OR v.notes LIKE '%135i%')"
    },
    {
        "id": "bmw_1m_e82",
        "family": "1M Coupe",
        "gen": "E82",
        "name": "BMW 1M Coupe (E82)",
        "make": "BMW",
        "model": "Seria 1",
        "variant": "1M E82",
        "years": "2011–2012",
        "engine": "3.0L Twin-Turbo N54 · 340 HP · RWD",
        "where": "v.make = 'BMW' AND (v.model = 'Seria 1' OR v.model = '1M') AND (v.variant LIKE '%1M%' OR v.notes LIKE '%1M%')"
    },
    {
        "id": "m2_f87",
        "family": "M2",
        "gen": "F87",
        "name": "BMW M2 (F87)",
        "make": "BMW",
        "model": "M2",
        "variant": "F87",
        "years": "2016–2021",
        "engine": "3.0L N55/S55 · 370-450 HP · RWD",
        "where": "v.make = 'BMW' AND (v.model = 'M2' OR v.variant LIKE '%F87%') AND (v.variant LIKE '%F87%' OR (v.year >= 2015 AND v.year <= 2021))"
    },
    {
        "id": "m2_g87",
        "family": "M2",
        "gen": "G87",
        "name": "BMW M2 (G87)",
        "make": "BMW",
        "model": "M2",
        "variant": "G87",
        "years": "2023–",
        "engine": "3.0L Twin-Turbo S58 · 460-480 HP · RWD",
        "where": "v.make = 'BMW' AND (v.model = 'M2' OR v.variant LIKE '%G87%') AND (v.variant LIKE '%G87%' OR v.year >= 2022)"
    },
    {
        "id": "bmw_m3_e46",
        "family": "M3",
        "gen": "E46",
        "name": "BMW M3 (E46)",
        "make": "BMW",
        "model": "M3",
        "variant": "E46 M3",
        "years": "2000–2006",
        "engine": "3.2L NA S54 · 343 HP · RWD",
        "where": "v.make = 'BMW' AND v.model = 'M3' AND (v.variant LIKE '%E46%' OR (v.year >= 2000 AND v.year <= 2006))"
    },
    {
        "id": "bmw_m3_e9x",
        "family": "M3",
        "gen": "E90 / E92 / E93",
        "name": "BMW M3 (E90 / E92 / E93)",
        "make": "BMW",
        "model": "M3",
        "variant": "E9x M3",
        "years": "2007–2013",
        "engine": "4.0L V8 NA S65 · 420-450 HP · RWD",
        "where": "v.make = 'BMW' AND v.variant = 'E9x M3'"
    },
    {
        "id": "bmw_m3_e36",
        "family": "M3",
        "gen": "E36",
        "name": "BMW M3 (E36)",
        "make": "BMW",
        "model": "M3",
        "variant": "E36 M3",
        "years": "1992–1999",
        "engine": "3.0 / 3.2L R6 S50 · 240-321 HP · RWD",
        "where": "v.make = 'BMW' AND v.variant = 'E36 M3'"
    },
    {
        "id": "m3_f80",
        "family": "M3",
        "gen": "F80",
        "name": "BMW M3 (F80)",
        "make": "BMW",
        "model": "M3",
        "variant": "F80",
        "years": "2014–2018",
        "engine": "3.0L Twin-Turbo S55 · 431-460 HP · RWD",
        "where": "v.make = 'BMW' AND (v.model = 'M3' OR v.variant LIKE '%F80%') AND (v.variant LIKE '%F80%' OR (v.year >= 2014 AND v.year <= 2019))"
    },
    {
        "id": "m4_f82",
        "family": "M4",
        "gen": "F82 / F83",
        "name": "BMW M4 (F82)",
        "make": "BMW",
        "model": "M4",
        "variant": "F82",
        "years": "2014–2020",
        "engine": "3.0L Twin-Turbo S55 · 431-500 HP · RWD",
        "where": "v.make = 'BMW' AND (v.model = 'M4' OR v.variant LIKE '%F82%' OR v.variant LIKE '%F83%') AND (v.year >= 2014 AND v.year <= 2020)"
    },
    {
        "id": "bmw_m5_e39",
        "family": "M5",
        "gen": "E39",
        "name": "BMW M5 (E39)",
        "make": "BMW",
        "model": "M5",
        "variant": "E39 M5",
        "years": "1998–2003",
        "engine": "4.9L V8 NA S62 · 400 HP · RWD",
        "where": "v.make = 'BMW' AND v.model = 'M5' AND (v.variant LIKE '%E39%' OR (v.year >= 1998 AND v.year <= 2003))"
    },
    {
        "id": "bmw_m5_e60",
        "family": "M5",
        "gen": "E60 / E61",
        "name": "BMW M5 (E60 / E61)",
        "make": "BMW",
        "model": "M5",
        "variant": "E60 M5",
        "years": "2005–2010",
        "engine": "5.0L V10 NA S85 · 507 HP · RWD",
        "where": "v.make = 'BMW' AND v.variant = 'E60 M5'"
    },
    {
        "id": "x3_m_f97",
        "family": "X3 M",
        "gen": "F97",
        "name": "BMW X3 M (F97)",
        "make": "BMW",
        "model": "X3 M",
        "variant": "F97",
        "years": "2019–2024",
        "engine": "3.0L Twin-Turbo S58 · 480-510 HP · AWD",
        "where": "v.make = 'BMW' AND (v.model = 'X3 M' OR (v.model = 'X3' AND v.variant LIKE '%F97%')) AND (v.variant NOT LIKE '%M40i%' AND v.model NOT LIKE '%M40i%')"
    },
    {
        "id": "x3_m40i_g01",
        "family": "X3 M40i",
        "gen": "G01",
        "name": "BMW X3 M40i (G01)",
        "make": "BMW",
        "model": "X3",
        "variant": "M40i G01",
        "years": "2017–2024",
        "engine": "3.0L Turbo B58 · 360 HP · AWD",
        "where": "v.make = 'BMW' AND (v.model = 'X3' OR v.model = 'X3 M40i') AND (v.variant LIKE '%M40i%' OR v.variant LIKE '%G01%') AND (v.model != 'X3 M' AND v.variant NOT LIKE '%F97%')"
    },
    {
        "id": "x3_m40d_g01",
        "family": "X3 M40d",
        "gen": "G01",
        "name": "BMW X3 M40d (G01)",
        "make": "BMW",
        "model": "X3",
        "variant": "M40d G01",
        "years": "2018–2024",
        "engine": "3.0L R6 Diesel B57 · 326-340 HP · xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'M40d G01'"
    },
    {
        "id": "bmw_z3_m",
        "family": "Z3 M",
        "gen": "E36/7 / E36/8",
        "name": "BMW Z3 M (Coupe / Roadster)",
        "make": "BMW",
        "model": "Z3",
        "variant": "Z3 M",
        "years": "1997–2002",
        "engine": "3.2L NA S50/S54 · 321-325 HP · RWD",
        "where": "v.make = 'BMW' AND v.model = 'Z3' AND (v.variant LIKE '%Z3 M%' OR v.power_hp >= 300)"
    },
    # European S2000s all have the 2.0 F20C; from 2004 a facelift (lighter wheels, a new gearbox, a softer ECU).
    {
        "id": "honda_s2000_ap1",
        "family": "S2000",
        "gen": "1999–2003",
        "name": "Honda S2000 (1999–2003)",
        "make": "Honda",
        "model": "S2000",
        "variant": "AP1",
        "years": "1999–2003",
        "engine": "2.0L VTEC F20C · 240 HP · RWD",
        "where": "v.make = 'Honda' AND v.model = 'S2000' AND COALESCE(v.year, 0) <= 2003"
    },
    {
        "id": "honda_s2000_lift",
        "family": "S2000",
        "gen": "2004–2009 (lift)",
        "name": "Honda S2000 (2004–2009, lift)",
        "make": "Honda",
        "model": "S2000",
        "variant": "AP1 lift",
        "years": "2004–2009",
        "engine": "2.0L VTEC F20C · 240 HP · RWD",
        "where": "v.make = 'Honda' AND v.model = 'S2000' AND v.year >= 2004"
    },
    {
        "id": "a45_w176",
        "family": "A45 AMG",
        "gen": "W176",
        "name": "Mercedes A45 AMG (W176)",
        "make": "Mercedes-Benz",
        "model": "Klasa A",
        "variant": "W176 A45 AMG",
        "years": "2013–2018",
        "engine": "2.0L Turbo M133 · 360-381 HP · 4MATIC",
        "where": "v.make = 'Mercedes-Benz' AND (v.model = 'Klasa A' OR v.model LIKE '%A 45%' OR v.model LIKE '%A45%') AND (v.variant LIKE '%W176%' OR v.variant LIKE '%A45%' OR v.power_hp >= 360)"
    },
    {
        "id": "c63_w204",
        "family": "C63 AMG",
        "gen": "W204",
        "name": "Mercedes C63 AMG (W204)",
        "make": "Mercedes-Benz",
        "model": "Klasa C",
        "variant": "W204 C63 AMG",
        "years": "2008–2015",
        "engine": "6.2L V8 M156 · 457-507 HP · RWD",
        "where": "v.make = 'Mercedes-Benz' AND (v.variant LIKE '%W204%' OR v.variant LIKE '%C63%' OR v.variant LIKE '%C 63%' OR (v.model = 'Klasa C' AND (v.power_hp >= 450 OR v.engine_cc > 6000)))"
    },
    {
        "id": "c63_w205",
        "family": "C63 AMG",
        "gen": "W205",
        "name": "Mercedes C63 AMG (W205)",
        "make": "Mercedes-Benz",
        "model": "Klasa C",
        "variant": "W205 C63 AMG",
        "years": "2014–2021",
        "engine": "4.0L V8 Biturbo M177 · 476-510 HP · RWD",
        "where": "v.make = 'Mercedes-Benz' AND v.variant = 'W205 C63 AMG'"
    },
    {
        "id": "cl55_c215",
        "family": "CL55 AMG",
        "gen": "C215",
        "name": "Mercedes CL55 AMG (C215)",
        "make": "Mercedes-Benz",
        "model": "CL",
        "variant": "CL55 AMG C215",
        "years": "2002–2006",
        "engine": "5.4L V8 Kompressor M113K · 500 HP · RWD",
        "where": "v.make = 'Mercedes-Benz' AND (v.model = 'CL' OR v.variant LIKE '%CL55%' OR v.variant LIKE '%C215%') AND (v.variant LIKE '%CL55%' OR v.power_hp >= 490)"
    },
    {
        "id": "clk63_w209",
        "family": "CLK63 AMG",
        "gen": "W209",
        "name": "Mercedes CLK63 AMG (W209)",
        "make": "Mercedes-Benz",
        "model": "Klasa CLK",
        "variant": "W209 CLK 63 AMG",
        "years": "2006–2009",
        "engine": "6.2L V8 M156 · 481 HP · RWD",
        "where": "v.make = 'Mercedes-Benz' AND (v.model = 'Klasa CLK' OR v.variant LIKE '%CLK 63%' OR v.variant LIKE '%CLK63%')"
    },
    {
        "id": "cls55_c219",
        "family": "CLS55 AMG",
        "gen": "C219",
        "name": "Mercedes CLS55 AMG (C219)",
        "make": "Mercedes-Benz",
        "model": "CLS",
        "variant": "C219 CLS 55 AMG",
        "years": "2004–2006",
        "engine": "5.4L V8 Kompressor M113K · 476 HP · RWD",
        "where": "v.make = 'Mercedes-Benz' AND (v.variant LIKE '%C219%' OR v.variant LIKE '%CLS 55%' OR v.variant LIKE '%CLS55%' OR (v.model = 'CLS' AND (v.power_hp >= 460 OR v.engine_cc = 5439)))"
    },
    {
        "id": "e55_w211",
        "family": "E55 AMG",
        "gen": "W211",
        "name": "Mercedes E55 AMG (W211)",
        "make": "Mercedes-Benz",
        "model": "Klasa E",
        "variant": "W211 E55 AMG",
        "years": "2003–2006",
        "engine": "5.4L V8 Kompressor M113K · 476 HP · RWD",
        "where": "v.make = 'Mercedes-Benz' AND COALESCE(v.variant, '') NOT LIKE '%E63%' AND (v.variant LIKE '%W211%' OR v.variant LIKE '%E55%' OR v.variant LIKE '%E 55%' OR (v.model = 'Klasa E' AND (v.power_hp >= 460 OR v.engine_cc = 5439)))"
    },
    {
        "id": "g55_w463",
        "family": "G55 AMG",
        "gen": "W463",
        "name": "Mercedes G55 AMG (W463)",
        "make": "Mercedes-Benz",
        "model": "Klasa G",
        "variant": "G55 AMG W463",
        "years": "2004–2012",
        "engine": "5.4L V8 Kompressor M113K · 476-507 HP · 4WD",
        "where": "v.make = 'Mercedes-Benz' AND COALESCE(v.variant, '') NOT LIKE 'W460%' AND (v.model = 'Klasa G' OR v.variant LIKE '%G55%' OR v.variant LIKE '%W463%') AND (v.variant LIKE '%G55%' OR v.power_hp >= 470)"
    },
    {
        "id": "gla45_x156",
        "family": "GLA45 AMG",
        "gen": "X156",
        "name": "Mercedes GLA45 AMG (X156)",
        "make": "Mercedes-Benz",
        "model": "GLA",
        "variant": "GLA45 AMG X156",
        "years": "2014–2019",
        "engine": "2.0L Turbo M133 · 360-381 HP · 4MATIC",
        "where": "v.make = 'Mercedes-Benz' AND (v.model = 'GLA' OR v.variant LIKE '%GLA45%' OR v.variant LIKE '%X156%') AND (v.variant LIKE '%GLA45%' OR v.power_hp >= 360)"
    },
    {
        "id": "s55_w220",
        "family": "S55 AMG",
        "gen": "W220",
        "name": "Mercedes S55 AMG (W220)",
        "make": "Mercedes-Benz",
        "model": "Klasa S",
        "variant": "S55 AMG W220",
        "years": "2002–2005",
        "engine": "5.4L V8 Kompressor M113K · 500 HP · RWD",
        "where": "v.make = 'Mercedes-Benz' AND COALESCE(v.variant, '') != 'W140' AND (v.model = 'Klasa S' OR v.variant LIKE '%S55%' OR v.variant LIKE '%W220%') AND (v.variant LIKE '%S55%' OR v.power_hp >= 490)"
    },
    {
        "id": "sl55_r230",
        "family": "SL55 AMG",
        "gen": "R230",
        "name": "Mercedes SL55 AMG (R230)",
        "make": "Mercedes-Benz",
        "model": "SL",
        "variant": "SL55 AMG R230",
        "years": "2001–2008",
        "engine": "5.4L V8 Kompressor M113K · 476-517 HP · RWD",
        "where": "v.make = 'Mercedes-Benz' AND (v.model = 'SL' OR v.variant LIKE '%SL55%' OR v.variant LIKE '%R230%') AND (v.variant LIKE '%SL55%' OR v.power_hp >= 470)"
    },
    {
        "id": "cayman_987",
        "family": "Cayman",
        "gen": "987",
        "name": "Porsche Cayman (987)",
        "make": "Porsche",
        "model": "Cayman",
        "variant": "Cayman 987",
        "years": "2005–2012",
        "engine": "3.4L Flat-6 NA · 295-330 HP · RWD",
        "where": "v.make = 'Porsche' AND v.model = 'Cayman' AND (v.variant LIKE '%987%' OR (v.year >= 2005 AND v.year <= 2012))"
    },
    {
        "id": "cayman_981",
        "family": "Cayman",
        "gen": "981",
        "name": "Porsche Cayman (981)",
        "make": "Porsche",
        "model": "Cayman",
        "variant": "Cayman 981 / GT4",
        "years": "2013–2016",
        "engine": "3.4L / 3.8L Flat-6 NA · 325-385 HP · RWD",
        # 2016 is the year of both the 981 and the 718: the variant decides it when it names one
        "where": "v.make = 'Porsche' AND v.model = 'Cayman' AND (v.variant LIKE '%981%' OR (v.year >= 2013 AND v.year <= 2016 "
                 "AND COALESCE(v.variant, '') NOT LIKE '%718%'))"
    },
    {
        "id": "cayman_718",
        "family": "Cayman",
        "gen": "718 (982)",
        "name": "Porsche 718 Cayman",
        "make": "Porsche",
        "model": "718 Cayman",
        "variant": "718 Cayman",
        "years": "2016–",
        "engine": "2.5L Turbo / 4.0L NA · 350-500 HP · RWD",
        "where": "v.make = 'Porsche' AND (v.model = '718' OR v.model = 'Cayman' OR v.model = '718 Cayman') AND (v.variant LIKE '%718%' "
                 "OR (v.year >= 2016 AND COALESCE(v.variant, '') NOT LIKE '%981%'))"
    },
    {
        "id": "macan_gen1",
        "family": "Macan",
        "gen": "95B",
        "name": "Porsche Macan Gen 1",
        "make": "Porsche",
        "model": "Macan",
        "variant": "Macan Gen 1 (S/GTS/Turbo)",
        "years": "2014–2018",
        "engine": "3.0L / 3.6L V6 Biturbo · 340-440 HP · AWD",
        "where": "v.make = 'Porsche' AND v.model = 'Macan' AND (v.variant LIKE '%Macan%' OR (v.year >= 2014 AND v.year <= 2018))"
    },
    {
        "id": "gr_yaris",
        "family": "GR Yaris",
        "gen": "GXPA16",
        "name": "Toyota GR Yaris",
        "make": "Toyota",
        "model": "GR Yaris",
        "variant": "GR Yaris",
        "years": "2020–",
        "engine": "1.6L 3-cyl Turbo · 261-280 HP · AWD",
        "where": "v.make = 'Toyota' AND (v.model = 'GR Yaris' OR (v.model = 'Yaris' AND (v.variant LIKE '%GR%' OR v.power_hp >= 250)))"
    },
    {
        "id": "bmw_m5_e34",
        "family": "M5",
        "gen": "E34",
        "name": "BMW M5 (E34)",
        "make": "BMW",
        "model": "M5",
        "variant": "E34 M5",
        "years": "1988–1995",
        "engine": "3.6 / 3.8L R6 S38 · 310-340 HP · RWD",
        "where": "v.make = 'BMW' AND v.variant = 'E34 M5'"
    },
    {
        "id": "m5_f10",
        "family": "M5",
        "gen": "F10",
        "name": "BMW M5 (F10)",
        "make": "BMW",
        "model": "M5",
        "variant": "F10 M5",
        "years": "2011–2017",
        "engine": "4.4L V8 Biturbo S63 · 560-600 HP · RWD",
        "where": "v.make = 'BMW' AND v.variant = 'F10 M5'"
    },
    {
        "id": "m5_f90",
        "family": "M5",
        "gen": "F90",
        "name": "BMW M5 (F90)",
        "make": "BMW",
        "model": "M5",
        "variant": "F90 M5",
        "years": "2018–2024",
        "engine": "4.4L V8 Biturbo S63 · 600-635 HP · M xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'F90 M5'"
    },
    # The F10 M550d (381 HP) ran until 2017, the G30 (400 HP) from 2017: the year, or in 2017 the power, tells them apart.
    {
        "id": "m550d_f10",
        "family": "M550d",
        "gen": "F10 / F11",
        "name": "BMW M550d (F10 / F11)",
        "make": "BMW",
        "model": "Seria 5",
        "variant": "M550d",
        "years": "2012–2017",
        "engine": "3.0L R6 Diesel N57S · 381 HP · xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'M550d' AND NOT (COALESCE(v.year, 0) >= 2018 OR (v.year = 2017 AND COALESCE(v.power_hp, 400) >= 390))"
    },
    {
        "id": "m550d_g30",
        "family": "M550d",
        "gen": "G30 / G31",
        "name": "BMW M550d (G30 / G31)",
        "make": "BMW",
        "model": "Seria 5",
        "variant": "M550d",
        "years": "2017–2020",
        "engine": "3.0L R6 Diesel B57S · 400 HP · xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'M550d' AND (COALESCE(v.year, 0) >= 2018 OR (v.year = 2017 AND COALESCE(v.power_hp, 400) >= 390))"
    },
    {
        "id": "bmw_545e_g30",
        "family": "545e",
        "gen": "G30",
        "name": "BMW 545e (G30)",
        "make": "BMW",
        "model": "Seria 5",
        "variant": "545e",
        "years": "2020–2023",
        "engine": "3.0L R6 Hybryda plug-in B58 · 394 HP · xDrive",
        "where": "v.make = 'BMW' AND v.variant = '545e'"
    },
    {
        "id": "m8_f9x",
        "family": "M8",
        "gen": "F91 / F92 / F93",
        "name": "BMW M8 (F91 / F92 / F93)",
        "make": "BMW",
        "model": "M8",
        "variant": "F9x M8",
        "years": "2019–",
        "engine": "4.4L V8 Biturbo S63 · 600-625 HP · M xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'F9x M8'"
    },
    {
        "id": "m340i_g20",
        "family": "M340i",
        "gen": "G20 / G21",
        "name": "BMW M340i (G20 / G21)",
        "make": "BMW",
        "model": "Seria 3",
        "variant": "M340i G20",
        "years": "2019–",
        "engine": "3.0L R6 Turbo B58 · 374-387 HP · xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'M340i G20'"
    },
    {
        "id": "m340d_g20",
        "family": "M340d",
        "gen": "G20 / G21",
        "name": "BMW M340d (G20 / G21)",
        "make": "BMW",
        "model": "Seria 3",
        "variant": "M340d G20",
        "years": "2020–",
        "engine": "3.0L R6 Diesel B57 · 340 HP · xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'M340d G20'"
    },
    {
        "id": "m440i_g22",
        "family": "M440i",
        "gen": "G22 / G23 / G26",
        "name": "BMW M440i (G22 / G23 / G26)",
        "make": "BMW",
        "model": "Seria 4",
        "variant": "M440i G22",
        "years": "2020–",
        "engine": "3.0L R6 Turbo B58 · 374 HP · xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'M440i G22'"
    },
    {
        "id": "m140i_f20",
        "family": "M140i",
        "gen": "F20 / F21",
        "name": "BMW M140i (F20 / F21)",
        "make": "BMW",
        "model": "Seria 1",
        "variant": "M140i F20",
        "years": "2016–2019",
        "engine": "3.0L R6 Turbo B58 · 340 HP · RWD / xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'M140i F20'"
    },
    # The G42 M240i (374 HP) came at the end of 2021: a 2022 car, a G42 VIN (WBA51…, 3MW…) or 2021 with 370+ HP.
    {
        "id": "m240i_f22",
        "family": "M240i",
        "gen": "F22 / F23",
        "name": "BMW M240i (F22 / F23)",
        "make": "BMW",
        "model": "Seria 2",
        "variant": "M240i",
        "years": "2016–2021",
        "engine": "3.0L R6 Turbo B58 · 340 HP · RWD / xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'M240i' AND NOT (COALESCE(v.year, 0) >= 2022 OR v.vin LIKE '3MW%' OR substr(v.vin, 4, 2) = '51' OR (v.year = 2021 AND COALESCE(v.power_hp, 0) >= 370))"
    },
    {
        "id": "m240i_g42",
        "family": "M240i",
        "gen": "G42",
        "name": "BMW M240i (G42)",
        "make": "BMW",
        "model": "Seria 2",
        "variant": "M240i",
        "years": "2021–",
        "engine": "3.0L R6 Turbo B58 · 374 HP · xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'M240i' AND (COALESCE(v.year, 0) >= 2022 OR v.vin LIKE '3MW%' OR substr(v.vin, 4, 2) = '51' OR (v.year = 2021 AND COALESCE(v.power_hp, 0) >= 370))"
    },
    {
        "id": "e63_w211",
        "family": "E63 AMG",
        "gen": "W211",
        "name": "Mercedes E63 AMG (W211)",
        "make": "Mercedes-Benz",
        "model": "Klasa E",
        "variant": "W211 E63 AMG",
        "years": "2006–2009",
        "engine": "6.2L V8 M156 · 514 HP · RWD",
        "where": "v.make = 'Mercedes-Benz' AND v.variant = 'W211 E63 AMG'"
    },
    {
        "id": "e63_w212",
        "family": "E63 AMG",
        "gen": "W212",
        "name": "Mercedes E63 AMG (W212)",
        "make": "Mercedes-Benz",
        "model": "Klasa E",
        "variant": "W212 E63 AMG",
        "years": "2009–2016",
        "engine": "6.2L V8 M156 / 5.5L V8 Biturbo M157 · 525-585 HP · RWD/4MATIC",
        "where": "v.make = 'Mercedes-Benz' AND v.variant = 'W212 E63 AMG'"
    },
    {
        "id": "e63_w213",
        "family": "E63 AMG",
        "gen": "W213",
        "name": "Mercedes E63 AMG (W213)",
        "make": "Mercedes-Benz",
        "model": "Klasa E",
        "variant": "W213 E63 AMG",
        "years": "2016–2023",
        "engine": "4.0L V8 Biturbo M177 · 571-612 HP · 4MATIC+",
        "where": "v.make = 'Mercedes-Benz' AND v.variant = 'W213 E63 AMG'"
    },
    {
        "id": "s_w140",
        "family": "Klasa S",
        "gen": "W140",
        "name": "Mercedes Klasa S (W140)",
        "make": "Mercedes-Benz",
        "model": "Klasa S",
        "variant": "W140",
        "years": "1991–1998",
        "engine": "2.8-6.0L R6 / V8 / V12, diesel · 150-408 HP · RWD",
        "where": "v.make = 'Mercedes-Benz' AND v.variant = 'W140'"
    },
    {
        "id": "w201_cosworth",
        "family": "190 E 2.3-16 / 2.5-16",
        "gen": "W201",
        "name": "Mercedes 190 E 2.3-16 / 2.5-16 Cosworth (W201, Evo I / II)",
        "make": "Mercedes-Benz",
        "model": "190",
        "variant": "W201 Cosworth",
        "years": "1984–1993",
        "engine": "2.3 / 2.5L Cosworth 16V R4 · 185-235 HP · RWD",
        "where": "v.make = 'Mercedes-Benz' AND v.variant = 'W201 Cosworth'"
    },
    {
        "id": "e_w124",
        "family": "Klasa E",
        "gen": "W124",
        "name": "Mercedes W124 (3.0 diesel, 300E-24, benzyna od 320)",
        "make": "Mercedes-Benz",
        "model": "Klasa E",
        "variant": "W124",
        "years": "1984–1997",
        "engine": "3.0L diesel · 3.2-6.0L R6 / V8 benzyna · 109-381 HP · RWD / 4Matic",
        "where": "v.make = 'Mercedes-Benz' AND v.variant = 'W124'"
    },
    # The G-Class up to the W464 is one scraper ("W460 / W461 / W463"); its generations are told apart
    # here by the VIN's chassis code (WDB460..., WDB461..., WDB463...; a US-spec WDC... VIN is a W463).
    # Without a VIN that says, the year does: before 1990 a W460, from 1990 (or no year) a W463 (the
    # W461, a work vehicle, is rare and named by its VIN).
    {
        "id": "g_w460",
        "family": "Klasa G",
        "gen": "W460",
        "name": "Mercedes Klasa G (W460)",
        "make": "Mercedes-Benz",
        "model": "Klasa G",
        "variant": "W460",
        "years": "1979–1992",
        "engine": "2.3-2.8L benzyna / 2.4-3.0L diesel · 72-156 HP · 4WD",
        "where": f"{G_BASE} AND (substr(v.vin, 4, 3) = '460' OR (substr(v.vin, 4, 3) NOT IN ('461', '463') "
                 "AND v.vin NOT LIKE 'WDC%' AND v.year < 1990))"
    },
    {
        "id": "g_w461",
        "family": "Klasa G",
        "gen": "W461",
        "name": "Mercedes Klasa G (W461)",
        "make": "Mercedes-Benz",
        "model": "Klasa G",
        "variant": "W461",
        "years": "1992–2022",
        "engine": "2.3L benzyna / 2.9-3.0L diesel · 72-211 HP · 4WD",
        "where": f"{G_BASE} AND substr(v.vin, 4, 3) = '461'"
    },
    {
        "id": "g_w463",
        "family": "Klasa G",
        "gen": "W463",
        "name": "Mercedes Klasa G (W463)",
        "make": "Mercedes-Benz",
        "model": "Klasa G",
        "variant": "W463",
        "years": "1990–2018",
        "engine": "3.0-6.0L benzyna / diesel · 113-630 HP · 4WD",
        "where": f"{G_BASE} AND (substr(v.vin, 4, 3) = '463' OR v.vin LIKE 'WDC%' "
                 "OR (substr(v.vin, 4, 3) NOT IN ('460', '461') AND COALESCE(v.year, 9999) >= 1990))"
    },
    {
        "id": "rsq3_8u",
        "family": "RS Q3",
        "gen": "8U",
        "name": "Audi RS Q3 (8U)",
        "make": "Audi",
        "model": "RS Q3",
        "variant": "RS Q3 8U",
        "years": "2013–2018",
        "engine": "2.5L TFSI R5 · 310-367 HP · quattro",
        "where": "v.make = 'Audi' AND v.model = 'RS Q3' AND v.variant = 'RS Q3 8U'"
    },
    {
        "id": "rsq3_f3",
        "family": "RS Q3",
        "gen": "F3",
        "name": "Audi RS Q3 (F3)",
        "make": "Audi",
        "model": "RS Q3",
        "variant": "RS Q3 F3",
        "years": "2019–",
        "engine": "2.5L TFSI R5 · 400 HP · quattro",
        "where": "v.make = 'Audi' AND v.model = 'RS Q3' AND v.variant = 'RS Q3 F3'"
    },
    {
        "id": "sq7_4m_tdi",
        "family": "SQ7",
        "gen": "4M",
        "name": "Audi SQ7 TDI (4M)",
        "make": "Audi",
        "model": "SQ7",
        "variant": "SQ7 4M TDI",
        "years": "2016–2020",
        "engine": "4.0L V8 TDI · 435 HP · quattro",
        "where": "v.make = 'Audi' AND v.variant = 'SQ7 4M TDI'"
    },
]

# ── Alpina ───────────────────────────────────────────────────────────────────
# Alpina is one scraper: its cars carry no model or variant that tells a B3 from a B10, so these
# entries have no rule ("where" is 0). alpina_model_id() reads the series and the BMW chassis from the
# ad's title (or the chassis from the VIN, WAPBF30…) when the car is approved; a car with no series in
# its title (an "Alpina package", a tuned BMW) is alpina_other.
ALPINA_BASE = "(v.make = 'Alpina' OR v.variant LIKE '%Alpina%' OR v.model LIKE '%Alpina%')"
ALPINA_SERIES = [
    # model (family), the series named in titles, generations: (chassis codes, label, first year, last
    # year, series that alone pick it, e.g. only an XB7 is a G07)
    ("B3 / D3", ("b3", "d3"), [
        (("e36",), "E36", 1993, 1998, ()), (("e46",), "E46", 1999, 2006, ()),
        (("e90", "e91", "e92", "e93"), "E90 / E91 / E92 / E93", 2007, 2012, ()),
        (("f30", "f31", "f34"), "F30 / F31", 2013, 2019, ()), (("g20", "g21"), "G20 / G21", 2020, None, ())]),
    ("B4 / D4", ("b4", "d4"), [
        (("f32", "f33", "f36"), "F32 / F33 / F36", 2014, 2020, ()), (("g22", "g23", "g26"), "G22 / G23 / G26", 2021, None, ())]),
    ("B5 / D5 / B10", ("b5", "d5", "b10"), [
        (("e28", "e34"), "E28 / E34", 1985, 1996, ()), (("e39",), "E39", 1997, 2003, ()),
        (("e60", "e61"), "E60 / E61", 2004, 2009, ()), (("f10", "f11"), "F10 / F11", 2010, 2016, ()),
        (("g30", "g31"), "G30 / G31", 2017, None, ())]),
    ("B6", ("b6",), [
        (("e63", "e64"), "E63 / E64", 2005, 2010, ()), (("f06", "f12", "f13"), "F06 / F12 / F13", 2011, 2018, ())]),
    ("B7 / B12", ("b7", "b12"), [
        (("e32", "e38"), "E32 / E38", 1988, 2001, ()), (("e65", "e66"), "E65 / E66", 2002, 2008, ()),
        (("f01", "f02"), "F01 / F02", 2009, 2015, ()), (("g11", "g12"), "G11 / G12", 2016, None, ())]),
    ("B8", ("b8",), [(("g14", "g15", "g16"), "G14 / G15 / G16", 2021, None, ())]),
    ("XD3 / XD4 / XB7", ("xd3", "xd4", "xb7"), [
        (("f25", "f26"), "F25", 2013, 2017, ()), (("g01", "g02"), "G01 / G02", 2018, None, ()),
        (("g07",), "G07", 2020, None, ("xb7",))]),
]
ALPINA_NOTES = {"alpina_xd3_f25": [{"text": "XD3 F25 (2013–2017) ma silnik N57 (3.0 Bi-Turbo diesel, 350 KM), nie M57. "
                                            "N57 uchodzi za mniej trwały niż M57.", "match": "xd3"}]}


def _alpina_id(family, chassis):
    return f"alpina_{family.split(' ')[0].lower()}_{chassis[0]}"


for _family, _series, _gens in ALPINA_SERIES:
    for _chassis, _gen, _first, _last, _only in _gens:
        _id = _alpina_id(_family, _chassis)
        STANDARD_MODELS.append({
            "id": _id, "family": _family, "gen": _gen, "name": f"Alpina {_family} ({_gen})", "make": "Alpina",
            "model": "Alpina", "variant": f"{_family} {_gen}", "years": f"{_first}–{_last or ''}", "engine": "",
            "where": "0", **({"notes": ALPINA_NOTES[_id]} if _id in ALPINA_NOTES else {})})
STANDARD_MODELS.append({
    "id": "alpina_other", "family": "Inne", "gen": "pakiety, bez serii", "name": "Alpina – inne (pakiety, bez serii)",
    "make": "Alpina", "model": "Alpina", "variant": "Alpina", "years": "", "engine": "", "where": "0"})


def alpina_model_id(vin, title, year):
    """The Alpina entry for a car: by a BMW chassis code in its title or VIN (it decides even against
    the series: a "B6 E36" is a 3 Series), else by the series in its title and the year. None when the
    title names no series."""
    text = (title or "").lower()
    words = set(re.findall(r"[a-z0-9]+", text)) | {(vin or "")[4:7].lower()}
    for family, _series, gens in ALPINA_SERIES:
        for chassis, *_ in gens:
            if words & set(chassis):
                return _alpina_id(family, chassis)
    for family, series, gens in ALPINA_SERIES:
        named = {s for s in series if re.search(rf"(?<![a-z0-9]){s}(?:s|v8s?)?(?![a-z0-9])", text)}
        if not named:
            continue
        own = [g for g in gens if named & set(g[4])]
        if own:
            return _alpina_id(family, own[0][0])
        if not year:
            return None
        usual = [g for g in gens if not g[4]]
        fits = [g for g in usual if g[2] <= year] or usual[:1]
        return _alpina_id(family, fits[-1][0])
    return None



# ── G-Class: the ad's words when the VIN does not say ────────────────────────
# The rules tell the W460, W461 and W463 apart by the VIN's chassis code, else by the year (before
# 1990 a W460). When the VIN does not say, the ad's title, then its description, decide before the
# year: a generation named outright, a work model (Greenliner, Professional: W461), or a name used
# only on the W463 (G 500, G 63, ...). Not "Wolf": the army name covers both the W460 and the W461. A description counts only when it points to one
# generation (some list all three).
G_CLASS_IDS = ("g_w460", "g_w461", "g_w463")
G_HINTS = [
    (re.compile(r"\bw ?461\b|greenliner|professional"), "g_w461"),
    (re.compile(r"\bw ?460\b"), "g_w460"),
    (re.compile(r"\bw ?463\b|\bg ?(?:320|350|400|500|550|36|63|65)\b"), "g_w463"),
]


def _g_hints(text):
    text = (text or "").lower()
    return {model_id for pattern, model_id in G_HINTS if pattern.search(text)}


def g_class_model_id(vin, title, description):
    """The G-Class generation the ad names, or None: when the VIN gives its chassis, or the ad points
    to none or to several."""
    vin = (vin or "").upper()
    if vin[3:6] in ("460", "461", "463") or vin.startswith("WDC"):
        return None
    for text in (title, description):
        found = _g_hints(text)
        if len(found) == 1:
            return found.pop()
        if found:
            return None
    return None


def _first_year(m):
    return int(m["years"][:4]) if m["years"][:4].isdigit() else 9999


STANDARD_MODELS = sorted(STANDARD_MODELS, key=lambda m: (m["make"], m["family"], _first_year(m)))

DEFAULT_MODEL_ID = "x3_m40i_g01"


# ── Models and their generations ─────────────────────────────────────────────
# /models picks a make, then a model, then one generation or all of them. A model ("family") is
# every entry with the same make and "family"; its id is f_<make>_<family>.
def family_id(entry):
    return "f_" + re.sub(r"[^a-z0-9]+", "_", f"{entry['make']} {entry['family']}".lower()).strip("_")


FAMILIES = {}
for _m in STANDARD_MODELS:
    FAMILIES.setdefault(family_id(_m), []).append(_m)

# Entries split into their generations: an old link (/models?model=m240i) opens the whole model.
LEGACY_IDS = {"m240i": "f_bmw_m240i", "m550d": "f_bmw_m550d", "ttrs": "f_audi_tt_rs",
              "honda_s2000": "f_honda_s2000", "audi_r8_v10": "f_audi_r8", "alpina_bmw": "f_alpina_b5_d5_b10"}


def _years(gens):
    firsts = [g["years"][:4] for g in gens if g["years"][:4].isdigit()]
    lasts = [g["years"][5:] for g in gens]
    last = "" if any(not y for y in lasts) else max(lasts)
    return f"{min(firsts)}–{last}" if firsts else ""


def get_selection(selection_id):
    """What /models shows for ?model=: one generation (a catalog entry) or a model with all its
    generations (a family id, or an id from before its generations were split). Each has "ids" (the
    model_ids to read), "where" (the rule for cars not assigned yet), "gens" (the model's generations)
    and "family_id". A model with one generation is that generation. None when unknown."""
    selection_id = LEGACY_IDS.get(selection_id, selection_id)
    entry = get_model(selection_id)
    gens = FAMILIES.get(family_id(entry)) if entry else FAMILIES.get(selection_id)
    if not gens:
        return None
    if entry or len(gens) == 1:
        entry = entry or gens[0]
        return {**entry, "ids": [entry["id"]], "gens": gens, "family_id": family_id(entry), "is_family": False}
    first = gens[0]
    return {"id": family_id(first), "ids": [g["id"] for g in gens], "gens": gens, "family_id": family_id(first),
            "is_family": True, "make": first["make"], "family": first["family"], "model": first["model"],
            "name": f"{first['make'].replace('Mercedes-Benz', 'Mercedes')} {first['family']}",
            "gen": "wszystkie generacje", "years": _years(gens),
            "engine": " · ".join(f"{g['gen']}: {g['engine'].split(' · ')[0]}" for g in gens if g["engine"]),
            "notes": [n for g in gens for n in g.get("notes", [])],
            "where": " OR ".join(f"({g['where']})" for g in gens)}


def model_notes(model_id, text="", year=None, all_notes=False):
    """The catalog's "Warto wiedzieć" notes for a car of this model: those whose "match" word is in the
    car's text (its make, model, variant and ad title) and whose "years" (first, last) hold its year.
    all_notes=True: every note of the model (the /models page).

    A catalog entry may have "notes": [{"text": ..., "match": "xd3", "years": (2013, 2017)}], both
    conditions optional. Notes are what is worth knowing about a model or one of its generations
    (an engine, a weak point), told in Polish."""
    model = get_model(model_id) or {}
    text = (text or "").lower()
    return [n["text"] for n in model.get("notes", [])
            if all_notes or ((not n.get("match") or n["match"] in text)
                             and (not n.get("years") or (year and n["years"][0] <= year <= n["years"][1])))]


_BY_ID = {m["id"]: m for m in STANDARD_MODELS}


def get_model(model_id):
    """Return the catalog entry for model_id, or None."""
    return _BY_ID.get(model_id)


def display_name(model_id, model, variant):
    """(model, generation) to show for a car: the catalog's when it has a model_id ("Klasa G", "W463"),
    else as scraped ("Klasa G", "W460 / W461 / W463")."""
    m = _BY_ID.get(model_id)
    return (m["family"], m["gen"]) if m else (model, variant)


def _pick_model_id(ids, variant):
    """One catalog id out of the generations whose rule matched, or None when ambiguous."""
    if len(ids) == 1:
        return ids[0]
    want = (variant or "").strip().lower()
    exact = [i for i in ids if want and get_model(i)["variant"].lower() == want]
    return exact[0] if len(exact) == 1 else None


def resolve_model_ids(conn, vin=None):
    """Map vin -> catalog model_id (or None if no rule or several rules match).

    One query evaluates every catalog rule, so it is cheap on D1 as well.
    Pass vin to resolve a single vehicle.
    """
    cols = ", ".join(f"({m['where']}) AS m{i}" for i, m in enumerate(STANDARD_MODELS))
    sql = f"SELECT v.vin, v.variant, {cols} FROM vehicles v"
    params = []
    if vin:
        sql += " WHERE v.vin = ?"
        params.append(vin)
    out = {}
    for row in conn.execute(sql, params).fetchall():
        ids = [m["id"] for i, m in enumerate(STANDARD_MODELS) if row[f"m{i}"]]
        out[row["vin"]] = _pick_model_id(ids, row["variant"])
    return out


def assign_model_id(conn, vin, preferred=None, title=None, description=None):
    """Store vehicles.model_id for vin: the scraper-declared id if it is in the
    catalog, otherwise the one the catalog rules resolve (an Alpina by its ad's
    title, alpina_model_id; a G-Class by the ad's words when its VIN does not
    say, g_class_model_id). Never overwrites a value that is already set.
    Returns the id or None."""
    model_id = preferred if get_model(preferred) else resolve_model_ids(conn, vin).get(vin)
    if model_id in G_CLASS_IDS:
        model_id = g_class_model_id(vin, title, description) or model_id
    if not model_id:
        car = conn.execute(f"SELECT v.year FROM vehicles v WHERE v.vin = ? AND {ALPINA_BASE}", (vin,)).fetchone()
        if car:
            model_id = alpina_model_id(vin, title, car["year"]) or "alpina_other"
    if model_id:
        conn.execute("UPDATE vehicles SET model_id = ? WHERE vin = ? AND model_id IS NULL", (model_id, vin))
    return model_id


def reassign_split_models(conn):
    """Give the cars of an entry split into its generations (LEGACY_IDS), and Alpinas without a
    model, the generation they belong to. Run once by migration 45. Returns {model_id: cars}."""
    legacy = list(LEGACY_IDS)
    marks = ", ".join("?" * len(legacy))
    cars = conn.execute(f"SELECT v.vin, v.year FROM vehicles v WHERE v.model_id IN ({marks}) "
                        f"OR (v.model_id IS NULL AND {ALPINA_BASE})", legacy).fetchall()
    years = {r["vin"]: r["year"] for r in cars}
    titles = {}
    vins = list(years)
    for i in range(0, len(vins), 90):        # D1 takes about 100 parameters a query
        chunk = vins[i:i + 90]
        for r in conn.execute(f"SELECT vin, raw_title FROM pending_listings WHERE vin IN ({', '.join('?' * len(chunk))}) "
                              "AND raw_title IS NOT NULL ORDER BY scraped_at", chunk).fetchall():
            titles[r["vin"]] = r["raw_title"]            # the newest ad's title wins
    conn.execute(f"UPDATE vehicles SET model_id = NULL WHERE model_id IN ({marks})", legacy)
    resolved = resolve_model_ids(conn) if vins else {}
    counts = {}
    for vin in vins:
        model_id = resolved.get(vin)
        if not model_id and conn.execute(f"SELECT 1 FROM vehicles v WHERE v.vin = ? AND {ALPINA_BASE}", (vin,)).fetchone():
            model_id = alpina_model_id(vin, titles.get(vin), years[vin]) or "alpina_other"
        if model_id:
            conn.execute("UPDATE vehicles SET model_id = ? WHERE vin = ?", (model_id, vin))
            counts[model_id] = counts.get(model_id, 0) + 1
    return counts


def model_menu():
    """The /models selector: [{"make", "families": [{"id", "name", "years", "gens"}]}], by make."""
    menu = {}
    for fid, gens in FAMILIES.items():
        menu.setdefault(gens[0]["make"], []).append(
            {"id": fid, "name": gens[0]["family"], "years": _years(gens), "gens": len(gens)})
    return [{"make": make, "families": fams} for make, fams in menu.items()]


def g_class_changes(conn):
    """The stored G-Classes whose ad names another generation than the one they have: [(vin, car_id,
    year, old, new, why)]. Migration 46 applies them (reassign_g_class)."""
    marks = ", ".join("?" * len(G_CLASS_IDS))
    cars = conn.execute(f"SELECT vin, car_id, year, model_id FROM vehicles WHERE model_id IN ({marks})",
                        G_CLASS_IDS).fetchall()
    ads = {}
    vins = [r["vin"] for r in cars]
    for i in range(0, len(vins), 90):        # D1 takes about 100 parameters a query
        chunk = vins[i:i + 90]
        for r in conn.execute(f"SELECT vin, raw_title, raw_description FROM pending_listings WHERE vin IN "
                              f"({', '.join('?' * len(chunk))}) ORDER BY scraped_at", chunk).fetchall():
            ads[r["vin"]] = (r["raw_title"], r["raw_description"])     # the newest ad wins
    changes = []
    for r in cars:
        title, description = ads.get(r["vin"], (None, None))
        new = g_class_model_id(r["vin"], title, description)
        if new and new != r["model_id"]:
            why = "tytuł" if len(_g_hints(title)) == 1 else "opis"
            changes.append((r["vin"], r["car_id"], r["year"], r["model_id"], new, why))
    return changes


def reassign_g_class(conn):
    """Give stored G-Classes the generation their ad names (g_class_changes). Returns the changes."""
    changes = g_class_changes(conn)
    for vin, _car_id, _year, _old, new, _why in changes:
        conn.execute("UPDATE vehicles SET model_id = ? WHERE vin = ?", (new, vin))
    return changes
