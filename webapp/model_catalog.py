"""Model generations shown in /models analytics and used by scripts (e.g. CEPiK sync).

Each entry's "where" is a SQL condition on the `vehicles v` alias.
"""

G_BASE = "v.make = 'Mercedes-Benz' AND v.variant = 'W460 / W461 / W463'"   # see the G-Class entries

STANDARD_MODELS = [
    {
        "id": "alpina_bmw",
        "name": "Alpina BMW (B3 / B5 / D3 / D5)",
        "make": "Alpina",
        "model": "Alpina",
        "variant": "B3 / B5 / D3 / D5",
        "years": "2005–",
        "engine": "Biturbo / D-Turbo · 350-600 HP · RWD/AWD",
        "where": "(v.make = 'Alpina' OR v.variant LIKE '%Alpina%' OR v.model LIKE '%Alpina%')",
        "notes": [
            {"text": "XD3 F25 (2013–2017) ma silnik N57 (3.0 Bi-Turbo diesel, 350 KM), nie M57. "
                     "N57 uchodzi za mniej trwały niż M57.",
             "match": "xd3", "years": (2013, 2017)},
        ],
    },
    {
        "id": "audi_r8_v8",
        "name": "Audi R8 V8 (Type 42)",
        "make": "Audi",
        "model": "R8",
        "variant": "Type 42 V8",
        "years": "2007–2015",
        "engine": "4.2L V8 FSI · 420-430 HP · Quattro",
        "where": "v.make = 'Audi' AND v.model = 'R8' AND (v.variant LIKE '%V8%' OR v.power_hp < 500)"
    },
    {
        "id": "audi_r8_v10",
        "name": "Audi R8 V10 (Type 42 / 4S)",
        "make": "Audi",
        "model": "R8",
        "variant": "Type 42 / 4S V10",
        "years": "2009–2023",
        "engine": "5.2L V10 FSI · 525-620 HP · Quattro",
        "where": "v.make = 'Audi' AND v.model = 'R8' AND (v.variant LIKE '%V10%' OR v.power_hp >= 500)"
    },
    {
        "id": "rs3_8v",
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
        "name": "Audi RS4 B9 Avant",
        "make": "Audi",
        "model": "RS4",
        "variant": "B9 Avant",
        "years": "2017–2024",
        "engine": "2.9L V6 Biturbo · 450 HP · Quattro",
        "where": "v.make = 'Audi' AND v.model = 'RS4' AND (v.variant LIKE '%B9%' OR (v.year >= 2017 AND v.year <= 2024)) AND (v.variant NOT LIKE '%B8%' AND (v.year >= 2017 OR v.year IS NULL))"
    },
    {
        "id": "ttrs",
        "name": "Audi TT RS",
        "make": "Audi",
        "model": "TT",
        "variant": "TT RS",
        "years": "2009–2023",
        "engine": "2.5L TFSI · 340-400 HP · Quattro",
        "where": "v.make = 'Audi' AND (v.model = 'TT RS' OR (v.model = 'TT' AND (v.variant LIKE '%RS%' OR v.power_hp >= 340)))"
    },
    {
        "id": "bmw_135i_e82",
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
        "name": "BMW Z3 M (Coupe / Roadster)",
        "make": "BMW",
        "model": "Z3",
        "variant": "Z3 M",
        "years": "1997–2002",
        "engine": "3.2L NA S50/S54 · 321-325 HP · RWD",
        "where": "v.make = 'BMW' AND v.model = 'Z3' AND (v.variant LIKE '%Z3 M%' OR v.power_hp >= 300)"
    },
    {
        "id": "honda_s2000",
        "name": "Honda S2000",
        "make": "Honda",
        "model": "S2000",
        "variant": "AP1 / AP2",
        "years": "1999–2009",
        "engine": "2.0L VTEC F20C · 240 HP · RWD",
        "where": "v.make = 'Honda' AND v.model = 'S2000'"
    },
    {
        "id": "a45_w176",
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
        "name": "BMW M5 (F90)",
        "make": "BMW",
        "model": "M5",
        "variant": "F90 M5",
        "years": "2018–2024",
        "engine": "4.4L V8 Biturbo S63 · 600-635 HP · M xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'F90 M5'"
    },
    {
        "id": "m550d",
        "name": "BMW M550d (F10 / F11 / G30 / G31)",
        "make": "BMW",
        "model": "Seria 5",
        "variant": "M550d",
        "years": "2012–",
        "engine": "3.0L R6 Diesel N57S / B57S · 381-400 HP · xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'M550d'"
    },
    {
        "id": "m8_f9x",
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
        "name": "BMW M140i (F20 / F21)",
        "make": "BMW",
        "model": "Seria 1",
        "variant": "M140i F20",
        "years": "2016–2019",
        "engine": "3.0L R6 Turbo B58 · 340 HP · RWD / xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'M140i F20'"
    },
    {
        "id": "m240i",
        "name": "BMW M240i (F22 / F23 / G42)",
        "make": "BMW",
        "model": "Seria 2",
        "variant": "M240i",
        "years": "2016–",
        "engine": "3.0L R6 Turbo B58 · 340-374 HP · RWD / xDrive",
        "where": "v.make = 'BMW' AND v.variant = 'M240i'"
    },
    {
        "id": "e63_w211",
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
        "name": "Audi SQ7 TDI (4M)",
        "make": "Audi",
        "model": "SQ7",
        "variant": "SQ7 4M TDI",
        "years": "2016–2020",
        "engine": "4.0L V8 TDI · 435 HP · quattro",
        "where": "v.make = 'Audi' AND v.variant = 'SQ7 4M TDI'"
    },
]

STANDARD_MODELS = sorted(STANDARD_MODELS, key=lambda m: (m["make"], m["name"]))

DEFAULT_MODEL_ID = "x3_m40i_g01"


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


def get_model(model_id):
    """Return the catalog entry for model_id, or None."""
    return next((m for m in STANDARD_MODELS if m["id"] == model_id), None)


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


def assign_model_id(conn, vin, preferred=None):
    """Store vehicles.model_id for vin: the scraper-declared id if it is in the
    catalog, otherwise the one the catalog rules resolve. Never overwrites a
    value that is already set. Returns the id or None."""
    model_id = preferred if get_model(preferred) else resolve_model_ids(conn, vin).get(vin)
    if model_id:
        conn.execute("UPDATE vehicles SET model_id = ? WHERE vin = ? AND model_id IS NULL", (model_id, vin))
    return model_id
