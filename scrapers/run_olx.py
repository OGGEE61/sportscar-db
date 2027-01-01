"""Run OLX scrapers.

Usage:
    python scrapers/run_olx.py              # runs all OLX models
    python scrapers/run_olx.py all          # runs all OLX models
    python scrapers/run_olx.py alpina       # runs only BMW Alpina OLX scraper
    python scrapers/run_olx.py next_4       # rotating window of 4 scrapers (used by the schedule)
"""
import sys
import os
import time
import random

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))
except ImportError:
    pass

from base_scraper import run, _log_run, LAST_RUN_STATUS, pick_longest_waiting
# Package-qualified: olx/ and otomoto/ share module names (bmw_m3_f80, ...)
from olx.bmw_alpina import CONFIG as ALPINA_OLX
from olx.bmw_x3_m_f97 import CONFIG as X3_M_OLX
from olx.bmw_x3_m40i_g01 import CONFIG as X3_M40I_OLX
from olx.audi_rs3_8v import CONFIG as RS3_8V_OLX
from olx.bmw_m3_f80 import CONFIG as M3_F80_OLX
from olx.bmw_m3_e46 import CONFIG as M3_E46_OLX
from olx.bmw_m3_e36 import CONFIG as M3_E36_OLX
from olx.bmw_m4_f82 import CONFIG as M4_F82_OLX
from olx.bmw_m2_f87 import CONFIG as M2_F87_OLX
from olx.bmw_m2_g87 import CONFIG as M2_G87_OLX
from olx.mercedes_c63_w204 import CONFIG as C63_W204_OLX

from olx.porsche_cayman_987 import CONFIG as CAYMAN_987_OLX
from olx.porsche_cayman_981 import CONFIG as CAYMAN_981_OLX
from olx.porsche_cayman_718 import CONFIG as CAYMAN_718_OLX
from olx.porsche_cayman_gt4_981 import CONFIG as CAYMAN_GT4_OLX
from olx.toyota_gr_yaris import CONFIG as GR_YARIS_OLX
from olx.honda_s2000 import CONFIG as S2000_OLX
from olx.audi_rs4_b85 import CONFIG as RS4_B85_OLX
from olx.audi_rs4_b9 import CONFIG as RS4_B9_OLX
from olx.mercedes_a45_w176 import CONFIG as A45_W176_OLX
from olx.mercedes_gla45_x156 import CONFIG as GLA45_X156_OLX
from olx.mercedes_cl55_c215 import CONFIG as CL55_C215_OLX
from olx.mercedes_clk63_w209 import CONFIG as CLK63_W209_OLX
from olx.mercedes_cls55_c219 import CONFIG as CLS55_C219_OLX
from olx.mercedes_e55_w211 import CONFIG as E55_W211_OLX
from olx.mercedes_g55_w463 import CONFIG as G55_W463_OLX
from olx.mercedes_s55_w220 import CONFIG as S55_W220_OLX
from olx.mercedes_sl55_r230 import CONFIG as SL55_R230_OLX
from olx.audi_r8_v8 import CONFIG as R8_V8_OLX
from olx.audi_r8_v10 import CONFIG as R8_V10_OLX
from olx.audi_ttrs import CONFIG as TTRS_OLX
from olx.bmw_1m_e82 import CONFIG as ONE_M_E82_OLX
from olx.bmw_135i_e82 import CONFIG as I135_E82_OLX
from olx.bmw_m5_e39 import CONFIG as M5_E39_OLX
from olx.bmw_m5_e34 import CONFIG as M5_E34_OLX
from olx.bmw_z3_m_coupe import CONFIG as Z3_M_OLX
from olx.porsche_macan_gen1 import CONFIG as MACAN_OLX
from olx.bmw_m5_f10 import CONFIG as M5_F10_OLX
from olx.bmw_m5_f90 import CONFIG as M5_F90_OLX
from olx.bmw_m5_e60 import CONFIG as M5_E60_OLX
from olx.bmw_m8 import CONFIG as M8_OLX
from olx.bmw_m3_e9x import CONFIG as M3_E9X_OLX
from olx.bmw_m340i_g20 import CONFIG as M340I_OLX
from olx.bmw_m440i_g22 import CONFIG as M440I_OLX
from olx.bmw_m140i_f20 import CONFIG as M140I_OLX
from olx.bmw_m240i import CONFIG as M240I_OLX
from olx.mercedes_e63_w211 import CONFIG as E63_W211_OLX
from olx.mercedes_e63_w212 import CONFIG as E63_W212_OLX
from olx.mercedes_e63_w213 import CONFIG as E63_W213_OLX
from olx.mercedes_c63_w205 import CONFIG as C63_W205_OLX
from olx.mercedes_s_w140 import CONFIG as S_W140_OLX
from olx.mercedes_e_w124 import CONFIG as E_W124_OLX
from olx.mercedes_190_w201 import CONFIG as W201_OLX
from olx.mercedes_g_w463 import CONFIG as G_W463_OLX
from olx.audi_rsq3_8u import CONFIG as RSQ3_8U_OLX
from olx.audi_rsq3_f3 import CONFIG as RSQ3_F3_OLX
from olx.audi_sq7_4m import CONFIG as SQ7_OLX
from olx.bmw_x3_m40d_g01 import CONFIG as X3_M40D_OLX
from olx.bmw_m550d import CONFIG as M550D_OLX
from olx.bmw_545e import CONFIG as I545E_OLX
from olx.bmw_m340d_g20 import CONFIG as M340D_OLX

ALL_OLX_FLEET = [
    ALPINA_OLX,
    X3_M_OLX,
    X3_M40I_OLX,
    RS3_8V_OLX,
    M3_F80_OLX,
    M3_E46_OLX,
    M3_E36_OLX,
    M4_F82_OLX,
    M2_F87_OLX,
    M2_G87_OLX,
    C63_W204_OLX,
    CAYMAN_987_OLX,
    CAYMAN_981_OLX,
    CAYMAN_718_OLX,
    CAYMAN_GT4_OLX,
    GR_YARIS_OLX,
    S2000_OLX,
    RS4_B85_OLX,
    RS4_B9_OLX,
    A45_W176_OLX,
    GLA45_X156_OLX,
    CL55_C215_OLX,
    CLK63_W209_OLX,
    CLS55_C219_OLX,
    E55_W211_OLX,
    G55_W463_OLX,
    S55_W220_OLX,
    SL55_R230_OLX,
    R8_V8_OLX,
    R8_V10_OLX,
    TTRS_OLX,
    ONE_M_E82_OLX,
    I135_E82_OLX,
    M5_E39_OLX,
    M5_E34_OLX,
    Z3_M_OLX,
    MACAN_OLX,
    M5_F10_OLX,
    M5_F90_OLX,
    M5_E60_OLX,
    M8_OLX,
    M3_E9X_OLX,
    M340I_OLX,
    M440I_OLX,
    M140I_OLX,
    M240I_OLX,
    E63_W211_OLX,
    E63_W212_OLX,
    E63_W213_OLX,
    C63_W205_OLX,
    S_W140_OLX,
    E_W124_OLX,
    W201_OLX,
    G_W463_OLX,
    RSQ3_8U_OLX,
    RSQ3_F3_OLX,
    SQ7_OLX,
    X3_M40D_OLX,
    M550D_OLX,
    I545E_OLX,
    M340D_OLX,
]

SCRAPER_MAP = {
    "alpina":   [ALPINA_OLX],
    "x3m":      [X3_M_OLX],
    "x3_m":     [X3_M_OLX],
    "x3_m40i":  [X3_M40I_OLX],
    "m40i":     [X3_M40I_OLX],
    "rs3":      [RS3_8V_OLX],
    "rs3_8v":   [RS3_8V_OLX],
    "m3":       [M3_F80_OLX, M3_E9X_OLX, M3_E46_OLX, M3_E36_OLX],
    "m3_e9x":   [M3_E9X_OLX],
    "m3_f80":   [M3_F80_OLX],
    "m3_e46":   [M3_E46_OLX],
    "m3_e36":   [M3_E36_OLX],
    "m4":       [M4_F82_OLX],
    "m2":       [M2_F87_OLX, M2_G87_OLX],
    "m2_f87":   [M2_F87_OLX],
    "m2_g87":   [M2_G87_OLX],
    "c63":      [C63_W204_OLX, C63_W205_OLX],
    "c63_w205": [C63_W205_OLX],
    "cayman_987": [CAYMAN_987_OLX],
    "987": [CAYMAN_987_OLX],
    "cayman_981": [CAYMAN_981_OLX],
    "981": [CAYMAN_981_OLX],
    "cayman_718": [CAYMAN_718_OLX],
    "718": [CAYMAN_718_OLX],
    "gt4": [CAYMAN_GT4_OLX],
    "cayman_gt4": [CAYMAN_GT4_OLX],
    "gr_yaris": [GR_YARIS_OLX],
    "s2000": [S2000_OLX],
    "rs4_b85": [RS4_B85_OLX],
    "rs4_b9": [RS4_B9_OLX],
    "cayman":   [CAYMAN_987_OLX, CAYMAN_981_OLX, CAYMAN_718_OLX, CAYMAN_GT4_OLX],
    "rs4":      [RS4_B85_OLX, RS4_B9_OLX],
    "a45": [A45_W176_OLX],
    "gla45": [GLA45_X156_OLX],
    "cl55": [CL55_C215_OLX],
    "clk63": [CLK63_W209_OLX],
    "cls55": [CLS55_C219_OLX],
    "e55": [E55_W211_OLX],
    "g55": [G55_W463_OLX],
    "s55": [S55_W220_OLX],
    "sl55": [SL55_R230_OLX],
    "r8_v8": [R8_V8_OLX],
    "r8_v10": [R8_V10_OLX],
    "ttrs": [TTRS_OLX],
    "1m": [ONE_M_E82_OLX],
    "135i": [I135_E82_OLX],
    "m5_e39": [M5_E39_OLX],
    "m5_e34": [M5_E34_OLX],
    "m5": [M5_E34_OLX, M5_E39_OLX, M5_E60_OLX, M5_F10_OLX, M5_F90_OLX],
    "m5_f90": [M5_F90_OLX],
    "m5_e60": [M5_E60_OLX],
    "m8": [M8_OLX],
    "m340i": [M340I_OLX],
    "m440i": [M440I_OLX],
    "m140i": [M140I_OLX],
    "m240i": [M240I_OLX],
    "m5_f10": [M5_F10_OLX],
    "z3_m": [Z3_M_OLX],
    "r8": [R8_V8_OLX, R8_V10_OLX],
    "macan": [MACAN_OLX],
    "e63": [E63_W211_OLX, E63_W212_OLX, E63_W213_OLX],
    "e63_w213": [E63_W213_OLX],
    "e63_w211": [E63_W211_OLX],
    "e63_w212": [E63_W212_OLX],
    "w140": [S_W140_OLX],
    "w124": [E_W124_OLX],
    "w201": [W201_OLX],
    "190": [W201_OLX],
    "g_w463": [G_W463_OLX],
    "rsq3": [RSQ3_8U_OLX, RSQ3_F3_OLX],
    "rsq3_8u": [RSQ3_8U_OLX],
    "rsq3_f3": [RSQ3_F3_OLX],
    "m340d": [M340D_OLX],
    "m550d": [M550D_OLX],
    "545e": [I545E_OLX],
    "x3_m40d": [X3_M40D_OLX],
    "sq7": [SQ7_OLX],
    "all":      ALL_OLX_FLEET,
}

if __name__ == "__main__":
    target = os.getenv("SCRAPER_TARGET")
    if not target and len(sys.argv) > 1:
        target = sys.argv[1].lower()
    if not target:
        target = "all"

    if target.startswith("next_") and target[5:].isdigit():
        # The scrapers that have waited longest, so a skipped or delayed GitHub schedule
        # run (they are best-effort) does not leave any out. If the API can't answer,
        # fall back to `count` consecutive scrapers by time slot.
        count = int(target[5:])
        slot = int(time.time() // (4 * 3600))
        scrapers_to_run = (pick_longest_waiting("olx", ALL_OLX_FLEET, count)
                           or [ALL_OLX_FLEET[(slot + i) % len(ALL_OLX_FLEET)] for i in range(count)])
    else:
        scrapers_to_run = SCRAPER_MAP.get(target, ALL_OLX_FLEET)
    print(f"Running OLX scraper target: {target} ({len(scrapers_to_run)} scraper(s))")

    totals = {"total": 0, "new": 0, "duplicate": 0}
    failed_models = []
    partial_models = []
    for i, cfg in enumerate(scrapers_to_run):
        label = f"{cfg.make} {cfg.model} {cfg.variant or ''}".strip()
        print(f"\n--- [{i+1}/{len(scrapers_to_run)}] {cfg.make} {cfg.model} (OLX) ---")
        try:
            results = run(cfg, post_to_api=True)
            totals["total"] += len(results)
            if LAST_RUN_STATUS.get(cfg.source) == "partial":
                partial_models.append(label)
        except Exception as e:
            print(f"Error running {cfg.make} {cfg.model}: {e}")
            failed_models.append(label)
            _log_run("error", f"Scraper '{label}' failed: {e}", source="olx")
        if (i + 1) < len(scrapers_to_run):
            time.sleep(random.uniform(2, 5))

    print(f"\nALL OLX DONE — {totals['total']} listings processed.")

    # Batch summary, like run_all.py does for Otomoto
    if len(scrapers_to_run) > 1:
        n = len(scrapers_to_run)
        if failed_models:
            status = "error"
            msg = f"Scheduled run finished with errors: {len(failed_models)}/{n} failed ({', '.join(failed_models)})."
        elif partial_models:
            status = "partial"
            msg = f"Scheduled run finished with {len(partial_models)}/{n} partial ({', '.join(partial_models)})."
        else:
            status = "success"
            msg = f"Scheduled run completed successfully: all {n} scrapers finished."
        _log_run(status, f"{msg} Processed {totals['total']} listings.", processed=totals["total"], source="olx")
