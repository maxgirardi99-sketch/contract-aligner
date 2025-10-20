# app.py  — Streamlit Cloud version (no installs, no tunnels)

from __future__ import annotations
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import List, Tuple, Optional
from calendar import monthrange
import pandas as pd
import streamlit as st

# ---------- Datums-Helper ----------
def _to_date(d) -> date:
    if isinstance(d, date):
        return d
    if isinstance(d, str):
        return datetime.fromisoformat(d).date()
    raise TypeError("Ungültiger Datumstyp. Verwende datetime.date oder ISO-String (YYYY-MM-DD).")

def add_months(d: date, months: int) -> date:
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    day = min(d.day, monthrange(y, m)[1])
    return date(y, m, day)

def months_between_floor(d1: date, d2: date) -> int:
    if d2 < d1:
        return -months_between_floor(d2, d1)
    y = d2.year - d1.year
    m = d2.month - d1.month
    guess = y * 12 + m
    while guess > 0 and add_months(d1, guess) > d2:
        guess -= 1
    while add_months(d1, guess + 1) <= d2:
        guess += 1
    return guess

# ---------- Anzeige: Jahre/Monate/Tage ----------
def _unit(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"

def fmt_ymd(months: int, days: int) -> str:
    jahre, monate = divmod(months, 12)
    return f"{_unit(jahre,'Jahr','Jahre')} {_unit(monate,'Monat','Monate')} {_unit(days,'Tag','Tage')}"

# ---------- Planungslogik ----------
MIN_EXT_MONTHS_DEFAULT = 36  # 3 Jahre
MAX_EXT_MONTHS_DEFAULT = 60  # 5 Jahre

@dataclass
class Plan:
    feasible: bool
    target_name: str
    steps: List[Tuple[date, Tuple[int,int], date]]  # (von, (monate,tage), neu)
    message: str

def _one_step_flexible(expiry: date, target: date, min_m: int, max_m: int) -> Optional[Tuple[int,int,date]]:
    min_date = add_months(expiry, min_m)
    max_date = add_months(expiry, max_m)
    if not (min_date <= target <= max_date):
        return None
    m = months_between_floor(expiry, target)
    m = max(min_m, min(m, max_m))
    base = add_months(expiry, m)
    while base > target and m > min_m:
        m -= 1
        base = add_months(expiry, m)
    if base > target:
        return None
    days = (target - base).days
    return m, days, base + timedelta(days=days)

def _two_step_flexible(expiry: date, target: date, min_m: int, max_m: int) -> Optional[List[Tuple[int,int,date]]]:
    A, B = add_months(expiry, min_m), add_months(expiry, max_m)      # Fenster Schritt 1
    L, U = add_months(target, -max_m), add_months(target, -min_m)    # erlaubte d1 für Schritt 2
    start = max(A, L)
    end = min(B, U)
    if start > end:
        return None
    d1_target = start

    # Schritt 1
    m1 = months_between_floor(expiry, d1_target)
    m1 = max(min_m, min(m1, max_m))
    base1 = add_months(expiry, m1)
    while base1 > d1_target and m1 > min_m:
        m1 -= 1
        base1 = add_months(expiry, m1)
    if base1 > d1_target:
        return None
    d1_days = (d1_target - base1).days
    d1 = base1 + timedelta(days=d1_days)

    # Schritt 2
    m2 = months_between_floor(d1, target)
    m2 = max(min_m, min(m2, max_m))
    base2 = add_months(d1, m2)
    while base2 > target and m2 > min_m:
        m2 -= 1
        base2 = add_months(d1, m2)
    if base2 > target:
        return None
    d2_days = (target - base2).days
    d2 = base2 + timedelta(days=d2_days)

    return [(m1, d1_days, d1), (m2, d2_days, d2)]

def build_plan(expiry: date, primary: date, fallback: date, min_m: int, max_m: int) -> List[Plan]:
    expiry = _to_date(expiry)
    plans: List[Plan] = []
    one = _one_step_flexible(expiry, primary, min_m, max_m)
    if one:
        m, d, d1 = one
        plans.append(Plan(True, "Hauptziel", [(expiry, (m,d), d1)], f"Direkt erreichbar bis {primary.isoformat()}"))
    two = _two_step_flexible(expiry, primary, min_m, max_m)
    if two:
        plans.append(Plan(True, "Hauptziel (zweistufig)",
                          [(expiry, (two[0][0], two[0][1]), two[0][2]),
                           (two[0][2], (two[1][0], two[1][1]), two[1][2])],
                          f"Erreichbar in zwei Schritten bis {primary.isoformat()}"))
    fb = _one_step_flexible(expiry, fallback, min_m, max_m)
    if fb:
        m, d, d1 = fb
        plans.append(Plan(True, "Ersatzdatum", [(expiry, (m,d), d1)], f"Direkt erreichbar bis {fallback.isoformat()}"))
    fb2 = _two_step_flexible(expiry, fallback, min_m, max_m)
    if fb2:
        plans.append(Plan(True, "Ersatzdatum (zweistufig)",
                          [(expiry, (fb2[0][0], fb2[0][1]), fb2[0][2]),
                           (fb2[0][2], (fb2[1][0], fb2[1][1]), fb2[1][2])],
                          f"Erreichbar in zwei Schritten bis {fallback.isoformat()}"))
    return plans

def best_plan(plans: List[Plan]) -> Plan:
    order = ["Hauptziel", "Hauptziel (zweistufig)", "Ersatzdatum", "Ersatzdatum (zweistufig)"]
    feas = [p for p in plans if p.feasible]
    if not feas:
        return Plan(False, "Keine Lösung", [], "Keine passende Verlängerung gefunden.")
    feas.sort(key=lambda p: order.index(p.target_name) if p.target_name in order else 999)
    return feas[0]

def level_targets(level: str) -> Tuple[date, date]:
    if level == "Stufe 1":
        return date(2029, 8, 4), date(2034, 8, 4)
    else:
        return date(2030, 8, 4), date(2035, 8, 4)

# ---------- UI ----------
st.set_page_config(page_title="Vertragsausrichtung", page_icon="📅", layout="centered")
st.title("📅 Vertragsausrichtungstool")
st.caption("Hilft, Vertragsverlängerungen auf ein gemeinsames Zieldatum auszurichten (zwischen 3 und 5 Jahren).")

with st.sidebar:
    st.header("Einstellungen")
    level = st.radio("Vertragsebene", ["Stufe 1", "Stufe 2"], index=0, horizontal=True)
    primary, fallback = level_targets(level)
    st.markdown(f"**Hauptziel:** `{primary}`  \n**Ersatzdatum:** `{fallback}`")

    colA, colB = st.columns(2)
    with colA:
        min_months = st.number_input("Minimale Verlängerung (Monate)", 1, 120, 36)
    with colB:
        max_months = st.number_input("Maximale Verlängerung (Monate)", 1, 120, 60)

st.subheader("Einzelvertrag")
expiry = st.date_input("Aktuelles Vertragsende / Entscheidungsdatum")
if st.button("Berechne Ausrichtung", use_container_width=True):
    plans = build_plan(expiry, primary, fallback, min_months, max_months)
    pick = best_plan(plans)
    if pick.feasible:
        st.success(f"Empfohlene Lösung: **{pick.target_name}** – {pick.message}")
        for (from_d, (m, d), new_d) in pick.steps:
            st.markdown(f"- Von **{from_d.isoformat()}** verlängern um **{fmt_ymd(m, d)}** → **{new_d.isoformat()}**")
    else:
        st.error(pick.message)

st.divider()
st.subheader("Mehrere Verträge (CSV-Upload)")
st.caption("CSV-Datei mit Spalte `expiry` (YYYY-MM-DD) hochladen.")

uploaded = st.file_uploader("CSV-Datei auswählen", type=["csv"])
if uploaded is not None:
    try:
        df = pd.read_csv(uploaded)
    except Exception as e:
        st.error(f"Fehler beim Lesen der CSV: {e}")
        st.stop()

    if "expiry" not in df.columns:
        st.error("CSV muss eine Spalte `expiry` enthalten (YYYY-MM-DD).")
    else:
        results = []
        for _, row in df.iterrows():
            raw = str(row["expiry"])
            try:
                d = date.fromisoformat(raw[:10])
            except Exception:
                results.append({"expiry": raw, "Empfehlung": "Ungültiges Datum"})
                continue
            plans = build_plan(d, primary, fallback, min_months, max_months)
            pick = best_plan(plans)
            if not pick.feasible:
                rec = "Keine passende Verlängerung"
            else:
                (from_d, (m, dd), new_d) = pick.steps[0]
                rec = f"{from_d.isoformat()} + {fmt_ymd(m, dd)} → {new_d.isoformat()} ({pick.target_name})"
            results.append({"expiry": d.isoformat(), "Empfehlung": rec})
        out = pd.DataFrame(results)
        st.dataframe(out, use_container_width=True)
        st.download_button("Ergebnisse herunterladen", out.to_csv(index=False), "ergebnisse.csv", "text/csv")


