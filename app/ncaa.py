"""
NCAA program model + division loader.

Reads the conference/team JSON in data/ncaa/ (compiled from NCAA/ITA/Wikipedia)
and turns each school into a `Program` with:
  - crest abbr + color (real overrides for marquee schools, deterministic else)
  - a hidden latent strength in [0,1] - the program's true tennis quality,
    seeded deterministically from (school, gender, season) with a per-conference
    prestige prior. The season is simulated from these; the Power Index (P5) then
    estimates them back out of results. Strength is never shown directly.

`build_squad()` turns a Program into a deterministic 6-player engine Team
(ladder: court 1 strongest -> court 6 weakest).
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import random
from dataclasses import dataclass, field

from engine import random_player, Team, DualFormat, CLASSIC
from . import scholarships

SEASON_SEED = 2026
# Per-league generation salt. Mixed into the roster RNG and roster pids so the
# SAME school|division|gender produces a DIFFERENT roster (players, attributes,
# pids) in each New League save. Set by app.world for the active world; ""
# means no active world (legacy). Determinism holds only WITHIN a league because
# the salt is stable for that league's lifetime.
WORLD_SALT = ""
_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "ncaa")

# Real crest abbr + color for marquee programs; everything else is derived.
SCHOOL_META = {
    "TCU": ("TCU", "#4d1979"), "Ohio State": ("OSU", "#bb0000"), "Texas": ("TEX", "#bf5700"),
    "Wake Forest": ("WAKE", "#9e7e38"), "Virginia": ("UVA", "#232d4b"), "Kentucky": ("UK", "#0033a0"),
    "Stanford": ("STAN", "#8c1515"), "Tennessee": ("TENN", "#ff8200"), "Oregon": ("ORE", "#154733"),
    "Florida": ("FLA", "#0021a5"), "USC": ("USC", "#990000"), "Baylor": ("BAY", "#154734"),
    "Texas A&M": ("TAMU", "#500000"), "Michigan": ("MICH", "#00274c"), "NC State": ("NCST", "#cc0000"),
    "Columbia": ("CLMB", "#9bcbeb"), "San Diego": ("USD", "#182b49"), "Old Dominion": ("ODU", "#003057"),
    "Cornell": ("COR", "#b31b1b"), "UC Santa Barbara": ("UCSB", "#003660"), "Pepperdine": ("PEPP", "#00205b"),
    "Harvard": ("HARV", "#a51c30"), "South Florida": ("USF", "#006747"), "Princeton": ("PRIN", "#ff6600"),
    "UCLA": ("UCLA", "#2d68c4"), "Georgia": ("UGA", "#ba0c2f"),
    "North Carolina": ("UNC", "#4b9cd3"), "Duke": ("DUKE", "#003087"), "Notre Dame": ("ND", "#0c2340"),
    # Jefferson's flagships. Pinned because the crest fallback takes the first
    # letter of up to four words: "University of Southern Jefferson" would come out
    # "UOSJ" rather than the western-convention USJ the owner wants (JU/JSU/USJ,
    # after Kansas University / Colorado University), and "Jefferson A&M University"
    # would come out "JAU" rather than JAMU, which is the form Texas A&M already
    # uses in this table. The colours are read off the OWNER-SUPPLIED marks
    # (scripts/import_owner_logos.py), so the crest accent agrees with the logo
    # beside it; USJ has no art yet and keeps its chosen navy.
    "University of Jefferson": ("JU", "#043e7c"),
    "Jefferson State University": ("JSU", "#003167"),
    "University of Southern Jefferson": ("USJ", "#1d2b53"),
    "Jefferson A&M University": ("JAMU", "#fcc624"),
}

# Per-conference tennis prestige prior (mean latent strength). Default 0.50.
CONF_PRESTIGE = {
    # === D1 conference prestige, re-leveled to agree with the 4-tier hierarchy
    # (CONF_TIER below). Tiers are the MASTER structure the owner hand-curates;
    # these priors are set so the prestige ranking falls out in tier order
    # (Blue Blood > Major > Mid > Low). Re-leveling a league moves its on-court
    # strength AND recruiting budget together (owner decision) — e.g. Yankee
    # promoted to Blue Blood, Heritage/UAA lifted to Major, CUSA dropped to Low.
    # --- Blue Blood (top) ---
    "Pac-16": 0.84, "SEC": 0.84, "ACC": 0.83, "Big 12": 0.82, "Big Ten": 0.81, "Yankee": 0.80,
    # --- Major / High-major ---
    "Ivy": 0.74, "WCC": 0.72, "MW": 0.69, "Big East": 0.68, "UAA": 0.67,
    # There is NO Jefferson conference in D1. The state's four D1 programs sit in
    # existing leagues — the flagship in the Pac-16, Jefferson State in the WAC,
    # Southern Jefferson in the Big West, Jefferson A&M in CUSA — and the Jefferson
    # Valley Conference is a D2 league (`CONF_PRESTIGE_D2`). Jefferson produces a lot
    # of players and most of them leave to play elsewhere, which is what happens to
    # California, Texas and Florida too; "a good tennis state" was never meant to
    # mean "a state that keeps its own kids".
    "Heritage": 0.66,
    # --- Mid-Major ---
    "Big West": 0.60, "CIC": 0.59, "Sun Belt": 0.58, "A-10": 0.57, "ASUN": 0.56,
    "MAC": 0.55, "WAC": 0.54, "CAA": 0.53, "Patriot": 0.52,
    # --- Low-Major (everyone else) ---
    "CUSA": 0.49, "SoCon": 0.47, "Southland": 0.46, "Meridian": 0.45, "Big Sky": 0.44, "MVC": 0.43,
    "Summit": 0.43, "Big South": 0.42, "Horizon": 0.42, "America East": 0.41, "OVC": 0.40,
    "MAAC": 0.39, "NEC": 0.38,
}

# D1 conference TIER hierarchy — the master 4-tier structure (Blue Blood / Major /
# Mid-Major / Low-Major), hand-curated by the owner. Drives the recruiting-budget
# bands (recruit_economy._D1_TIER_BANDS) and the tournament AQ seeding bonus
# (seasonmode). CONF_PRESTIGE above is re-leveled to agree with these tiers, so
# budget, on-court strength, and seeding all follow one hierarchy.
CONF_TIER = {
    "Pac-16": "top", "SEC": "top", "ACC": "top", "Big 12": "top", "Big Ten": "top", "Yankee": "top",
    "Ivy": "major", "WCC": "major", "MW": "major", "Big East": "major",
    "UAA": "major", "Heritage": "major",
    "Big West": "mid", "CIC": "mid", "Sun Belt": "mid", "A-10": "mid", "ASUN": "mid",
    "MAC": "mid", "WAC": "mid", "CAA": "mid", "Patriot": "mid",
    "CUSA": "low", "SoCon": "low", "Southland": "low", "Meridian": "low", "Big Sky": "low",
    "MVC": "low", "Summit": "low", "Big South": "low", "Horizon": "low", "America East": "low",
    "OVC": "low", "MAAC": "low", "NEC": "low",
}

# D2 / D3 priors are keyed by conference NAME (abbrs collide across divisions —
# e.g. MIAA is D2 Mid-America AND D3 Michigan, GNAC is D2 Great Northwest AND D3
# Great Northeast). The ALIASES map the data-file abbr (optionally suffixed -D2 /
# -D3 to disambiguate collisions) to the name. Resolved via conf_prestige().
CONF_PRESTIGE_D2 = {
    "Sunshine State": 0.62, "Peach Belt": 0.61, "Gulf South": 0.59, "Lone Star": 0.57,
    "Mid-America Intercollegiate": 0.56, "Pacific West": 0.55, "Great Lakes Intercollegiate": 0.54,
    "Great Lakes Valley": 0.53, "South Atlantic": 0.52, "Conference Carolinas": 0.51,
    "Jefferson Valley Conference": 0.54,
    "California Collegiate": 0.50, "Great Midwest": 0.49, "Pennsylvania State Athletic": 0.48,
    "Rocky Mountain Athletic": 0.47, "Northeast-10": 0.46, "East Coast": 0.45, "Great American": 0.45,
    "Great Northwest Athletic": 0.44, "Mountain East": 0.44, "Northern Sun": 0.43,
    "Central Atlantic": 0.42, "D2 Independent": 0.40, "Southern Intercollegiate Athletic": 0.36,
    "Central Intercollegiate Athletic": 0.35,
    # Jefferson's D2 league — the state's regional publics, four of them absorbed
    # from programs that stood on Jefferson ground (Oregon Tech, Southern Oregon,
    # Cal Poly Humboldt, Chico State). Priced just above the Great Northwest and
    # California Collegiate leagues those four came from.
    "Jefferson Collegiate Conference": 0.48,
}
CONF_PRESTIGE_D2_ALIASES = {
    "SSC": "Sunshine State", "PBC": "Peach Belt", "GSC": "Gulf South", "LSC": "Lone Star",
    "MIAA": "Mid-America Intercollegiate", "PacWest": "Pacific West",
    "GLIAC": "Great Lakes Intercollegiate", "GLVC": "Great Lakes Valley", "SAC": "South Atlantic",
    "JVC": "Jefferson Valley Conference",
    "CC": "Conference Carolinas", "CCAA": "California Collegiate", "G-MAC": "Great Midwest",
    "PSAC": "Pennsylvania State Athletic", "RMAC": "Rocky Mountain Athletic", "NE10": "Northeast-10",
    "ECC": "East Coast", "GAC": "Great American", "GNAC-D2": "Great Northwest Athletic",
    "MEC": "Mountain East", "NSIC": "Northern Sun", "CACC": "Central Atlantic",
    "SIAC": "Southern Intercollegiate Athletic", "CIAA": "Central Intercollegiate Athletic",
    "JCC": "Jefferson Collegiate Conference",
}
CONF_PRESTIGE_D3 = {
    "University Athletic Association": 0.65, "NESCAC": 0.63, "SCIAC": 0.61, "Centennial": 0.58,
    "North Coast Athletic": 0.56, "NEWMAC": 0.55, "Liberty League": 0.54,
    "Southern Collegiate Athletic": 0.53, "Old Dominion Athletic": 0.52, "Coast-To-Coast": 0.52,
    "Southern Athletic Association": 0.51, "MIAC": 0.50, "Northwest Conference": 0.50,
    "SUNYAC": 0.49, "Landmark": 0.48, "CCIW": 0.48, "Middle Atlantic": 0.48,
    "MAC Commonwealth": 0.48, "MAC Freedom": 0.48, "American Rivers": 0.47, "Ohio Athletic": 0.46,
    "Empire 8": 0.46, "Michigan Intercollegiate": 0.45, "WIAC": 0.45, "American Southwest": 0.44,
    "United East": 0.44, "Conference of New England": 0.44, "Atlantic East": 0.43, "USA South": 0.43,
    "Heartland Collegiate": 0.43, "Presidents' Athletic": 0.42, "St. Louis Intercollegiate": 0.42,
    "Little East": 0.41, "Northern Athletics Collegiate": 0.41, "Allegheny Mountain Collegiate": 0.40,
    "Skyline": 0.40, "Great Northeast Athletic": 0.40, "North Atlantic": 0.39,
    "Upper Midwest Athletic": 0.38, "MASCAC": 0.37, "CUNYAC": 0.35, "D3 Independent": 0.40,
    "Collegiate Conference of the South": 0.58, "Midwest Conference": 0.46,
    "New Jersey Athletic": 0.60,
    # The promoted NAIA HBCU conference: a top-of-D3 prestige league so its members
    # land in the Top-20 D3 gem pool (recruit_economy._d3_top_keys) and out-recruit
    # their level — the D3 analogue of the D4 academic-elite bump.
    "Legacy League": 0.60,
    # Western Sky = the CA/VI/GU-relocated half of the Legacy League (same HBCU
    # programs), so it keeps the Legacy League's 0.60 gem-pool treatment. Western
    # Seas = the relocated half of the D3 Great Northeast (GNAC-D3), so it inherits
    # that league's 0.40. See docs/AAR-western-sky-seas-conference-split.md.
    "Western Sky Conference": 0.60,
    "Western Seas Athletic Conference": 0.40,
    # Western-fill conferences (see docs/AAR-western-sky-seas-conference-split.md):
    # a fictional Cal State expansion + a Pacific-coast catch-all of relocated/revived
    # small colleges. Normal mid-pack D3 priors.
    "Golden State Athletic Association": 0.44,
    "Pacific Frontier Conference": 0.42,
    # Jefferson's D3 league — three relocated Golden State campuses plus five
    # net-new small colleges. Inherits the GSAA's 0.44 (they are literally the
    # same campuses), which sits deliberately BELOW the 0.60 gem line so the new
    # state doesn't collect a hidden-gem bump it hasn't earned.
    "Jefferson Athletic Association": 0.44,
}
CONF_PRESTIGE_D3_ALIASES = {
    "CCS": "Collegiate Conference of the South", "MWC": "Midwest Conference",
    "NJAC": "New Jersey Athletic",
    "NCAC": "North Coast Athletic",   # UAA moved up to D1 (see CONF_PRESTIGE["UAA"])
    "SCAC": "Southern Collegiate Athletic", "ODAC": "Old Dominion Athletic", "C2C": "Coast-To-Coast",
    "SAA": "Southern Athletic Association", "NWC": "Northwest Conference", "ARC": "American Rivers",
    "OAC": "Ohio Athletic", "MIAA-D3": "Michigan Intercollegiate", "ASC": "American Southwest",
    "CNE": "Conference of New England", "HCAC": "Heartland Collegiate", "PAC": "Presidents' Athletic",
    "SLIAC": "St. Louis Intercollegiate", "LEC": "Little East", "NACC": "Northern Athletics Collegiate",
    "AMCC": "Allegheny Mountain Collegiate", "GNAC-D3": "Great Northeast Athletic", "NAC": "North Atlantic",
    "UMAC": "Upper Midwest Athletic", "JAA": "Jefferson Athletic Association",
    # MAC Commonwealth / MAC Freedom data abbrs carry spaces and match by name.
}


def _merge_div_priors(names: dict, aliases: dict) -> dict:
    """Flatten a name-keyed division prior dict to data-file abbrs."""
    out = {abbr: names[nm] for abbr, nm in aliases.items() if nm in names}
    for nm, val in names.items():        # conferences whose data abbr IS the name
        out.setdefault(nm, val)
    return out


# Fold D2/D3 priors into the one abbr-keyed table. Abbrs are unique across
# divisions — the only collisions (MIAA, GNAC) were renamed in the data to
# MIAA-D3 / GNAC-D2 / GNAC-D3, matching the alias suffixes.
CONF_PRESTIGE.update(_merge_div_priors(CONF_PRESTIGE_D2, CONF_PRESTIGE_D2_ALIASES))
CONF_PRESTIGE.update(_merge_div_priors(CONF_PRESTIGE_D3, CONF_PRESTIGE_D3_ALIASES))


def conf_prestige(conf_abbr: str, division: str | None = None) -> float:
    """Conference prestige prior for a data-file abbr (now unique across all
    divisions). `division` is accepted for caller compatibility but unused."""
    return CONF_PRESTIGE.get(conf_abbr, 0.50)


def conf_tier(conf_abbr: str, division: str | None = None) -> str:
    """The conference's tier in the master 4-tier hierarchy (top/major/mid/low).
    D1 uses the canonical CONF_TIER map; unknown abbrs (incl. other divisions,
    which don't tier recruiting budgets — D2 is flat, D3/D4 unfunded) default to
    'low'."""
    return CONF_TIER.get(conf_abbr, "low")

# --------------------------------------------------------------------------
# Prestige + academics — the two recruiting levers.
#   • prestige  = athletic brand pull (a low-major D1 still outdraws most D3s).
#   • academics = academic profile (Ivies, NESCAC/UAA/Centennial D3s, the
#     service academies). High-academic recruits weigh this heavily, so a
#     smart, strong kid can pick an Ivy or a NESCAC school over a low-major D1 —
#     which is exactly how the real tennis world distributes that talent.
# Both are stable program traits in [0,1], separate from the hidden per-season
# `strength` (current on-court quality).
# --------------------------------------------------------------------------
# Division sets the prestige BAND: every D1 outranks every D2, which outranks
# every D3 (a low-major D1 still has more athletic brand pull than the best D3).
# Within D1 the conference prior then separates P5 > mid-major > low-major.
DIVISION_PRESTIGE = {"D1": 0.66, "D2": 0.40, "D3": 0.26, "D4": 0.20}

# Athletic brand bump on top of the conference prior, per program. Keys are the
# canonical school names used in the data files (e.g. UNC → "North Carolina").
PRESTIGE_SCHOOLS = {
    # --- D1 ---
    "Texas": 0.14, "Virginia": 0.14, "Ohio State": 0.14, "TCU": 0.13,
    "Georgia": 0.12, "Stanford": 0.12, "Wake Forest": 0.12,
    "Florida": 0.10, "Texas A&M": 0.10, "North Carolina": 0.10, "USC": 0.10,
    "UCLA": 0.10, "Baylor": 0.09, "Duke": 0.09, "Oklahoma": 0.09, "Auburn": 0.09,
    "Tennessee": 0.07, "Michigan": 0.07, "Illinois": 0.07, "South Carolina": 0.07,
    "Kentucky": 0.08, "Mississippi State": 0.06, "NC State": 0.06,
    "Arizona": 0.06, "Arizona State": 0.06, "Pepperdine": 0.08, "San Diego": 0.07,
    "Columbia": 0.07, "Harvard": 0.07, "Princeton": 0.06, "Cornell": 0.06,
    "Penn": 0.05, "Yale": 0.05, "Dartmouth": 0.03, "Brown": 0.03,
    "Cal": 0.06, "Oklahoma State": 0.06, "UCF": 0.05, "LSU": 0.05, "Clemson": 0.05,
    "Florida State": 0.05, "Miami": 0.04, "Texas Tech": 0.04, "Rice": 0.04,
    "Tulsa": 0.04, "Middle Tennessee": 0.04, "Old Dominion": 0.03,
    "UC Santa Barbara": 0.03, "Santa Clara": 0.03, "Memphis": 0.03, "South Florida": 0.03,
    "Liberty": 0.02, "Boise State": 0.02, "Grand Canyon": 0.02, "East Tennessee State": 0.02,
    # --- D2 ---
    "Barry": 0.20, "West Florida": 0.17, "Flagler": 0.16, "Valdosta State": 0.16,
    "Nova Southeastern": 0.14, "Columbus State": 0.13, "Washburn": 0.12, "UT Tyler": 0.11,
    "North Georgia": 0.11, "Embry-Riddle": 0.10, "Saint Leo": 0.10, "Lynn": 0.10,
    "Azusa Pacific": 0.09, "Lubbock Christian": 0.08, "Catawba": 0.08,
    "Florida Southern": 0.07, "Rollins": 0.07, "Midwestern State": 0.07,
    "Grand Valley State": 0.06, "Wayne State (MI)": 0.06, "West Alabama": 0.06,
    "Indianapolis": 0.05, "Wingate": 0.05, "Lee": 0.04, "Mississippi College": 0.04,
    "Lander": 0.04, "Harding": 0.03, "Tiffin": 0.03, "Charleston (WV)": 0.03,
    "Findlay": 0.02, "Point Loma Nazarene": 0.02, "St. Mary's (TX)": 0.02,
    # --- D1: academic schools recently promoted. Athletically they're low-major
    #         (the conference prior carries them); only a slight brand edge so they
    #         don't inherit the big D3 bumps that would inflate them in D1. ---
    "Emory": 0.04, "Washington University in St. Louis": 0.04, "Carnegie Mellon": 0.04,
    "Johns Hopkins": 0.02, "Chicago": 0.02,
    # --- D3: the academic "power programs". A clear prestige tier above the rest
    #         of D3 so the best D3-level recruits flow to them. Benchmarked off
    #         relative academic standing, then tuned to the game's prestige scale —
    #         everyone here sits well clear of the unbumped D3 baseline. ---
    "Williams": 0.18, "Amherst": 0.18, "Tufts": 0.17, "Middlebury": 0.17,
    "Pomona-Pitzer": 0.17, "Claremont-Mudd-Scripps": 0.17, "Swarthmore": 0.17,
    "Bowdoin": 0.16, "Caltech": 0.16, "Haverford": 0.16, "Carleton": 0.16,
    "Hamilton": 0.14, "Wesleyan": 0.14, "Colby": 0.14, "Grinnell": 0.14,
    "Bates": 0.13, "Macalester": 0.13,
    "Connecticut College": 0.12, "Trinity (CT)": 0.12, "Franklin & Marshall": 0.12,
    "Kenyon": 0.12, "Denison": 0.12, "RPI": 0.12, "RIT": 0.12,
    "Oberlin": 0.11, "MIT": 0.11,
    "Chapman": 0.10, "Gettysburg": 0.10, "Dickinson": 0.10, "St. Olaf": 0.10,
    "Union (NY)": 0.10, "Clarkson": 0.10,
    "Redlands": 0.08, "Wooster": 0.08, "Skidmore": 0.08,
    # --- D3: athletic powers (not academic-elite) that still out-recruit the field. ---
    "Trinity (TX)": 0.12, "Gustavus Adolphus": 0.10, "Mary Washington": 0.10,
    "Christopher Newport": 0.10, "Washington and Lee": 0.08, "TCNJ": 0.07,
    "Babson": 0.06, "Vassar": 0.05, "Whitman": 0.05,
    # Elite HBCU flagships — a clear brand bump so they sit atop their D4 band.
    "Morehouse": 0.15, "Spelman": 0.15,
    # --- Jefferson: the state flagship and its land-grant HBCU. Modest bumps —
    # these are new programs in a mid-tier league, meant to climb on dynamic
    # prestige momentum rather than arrive pre-made.
    "University of Jefferson": 0.12, "Jefferson A&M University": 0.13,
}

# Per-conference academic prior (default by division below). Academic leagues
# across all three divisions.
ACADEMIC_CONF = {
    "Ivy": 0.97, "Patriot": 0.82, "Big East": 0.62, "ACC": 0.62, "Big Ten": 0.60,
    # D3 academic conferences
    "NESCAC": 0.96, "UAA": 0.95, "Centennial": 0.92, "Liberty League": 0.86,
    "NEWMAC": 0.86, "SCIAC": 0.86, "NCAC": 0.82, "MWC": 0.80, "SAA": 0.80,
    "ODAC": 0.70, "CCIW": 0.68, "Empire 8": 0.66,
}

# Academic powerhouses regardless of league (overrides the conference prior).
ACADEMIC_SCHOOLS = {
    # D1
    "Stanford": 0.97, "Duke": 0.95, "Northwestern": 0.93, "Vanderbilt": 0.93,
    "Notre Dame": 0.93, "Rice": 0.93, "Virginia": 0.90, "Georgia Tech": 0.90,
    "Michigan": 0.88, "North Carolina": 0.88, "California": 0.90, "Wake Forest": 0.88,
    "Boston College": 0.85, "USC": 0.82, "Columbia": 0.97, "Cornell": 0.95,
    "Harvard": 0.99, "Princeton": 0.99, "Yale": 0.98, "Pennsylvania": 0.97,
    "Brown": 0.96, "Dartmouth": 0.96, "Army": 0.86, "Navy": 0.86, "Air Force": 0.85,
    # D3 academic flagships
    "MIT": 0.99, "Caltech": 0.99, "Chicago": 0.98, "Washington University": 0.96,
    "Johns Hopkins": 0.96, "Emory": 0.95, "Carnegie Mellon": 0.95, "Swarthmore": 0.97,
    "Williams": 0.96, "Amherst": 0.96, "Pomona-Pitzer": 0.95, "Bowdoin": 0.95,
    "Middlebury": 0.94, "Tufts": 0.93, "Wellesley": 0.93, "Carleton": 0.94,
    "Haverford": 0.93, "Wesleyan": 0.92, "Bates": 0.91, "Colby": 0.91,
    "Case Western Reserve": 0.92, "Brandeis": 0.92, "NYU": 0.90, "Rochester": 0.90,
    "Kenyon": 0.88, "Claremont-Mudd-Scripps": 0.93, "Sarah Lawrence": 0.90,
    # Engineering/tech + LAC academics in D1 Meridian (the "nerdy major conference")
    "WPI": 0.88, "Illinois Tech": 0.86, "Clarkson": 0.83, "Union (NY)": 0.88,
    "RIT": 0.82, "St. Lawrence": 0.85,
    # Elite academic add-ins to D4 (no real varsity athletics; here for the sim)
    "Reed": 0.93,
    # Service academies are strong academics (Army/Navy/Air Force tagged above)
    "Coast Guard": 0.86, "Merchant Marine": 0.86,
    # Elite HBCU flagships — tagged >= 0.85 so they draw the D4 gem-hunting
    # allocation (recruit_economy._d3d4_funded) and recruit above their level,
    # regardless of which conference they sit in.
    "Morehouse": 0.88, "Spelman": 0.88,
    # Jefferson's D4 academic tier. These MUST be set: recruit_economy.
    # d4_academic_min derives each D4 program's admissions gate from its academic
    # rating, so an unset D4 falls to the 0.50 default and admits nearly anyone —
    # which would make Jefferson's liberal-arts colleges the softest in the tier.
    "College of Jefferson": 0.80, "Ashbury College": 0.86, "New Leiden College": 0.83,
}


# Each division occupies its OWN, non-overlapping prestige band — D3 < D2 < D1 with
# clear gaps — and D1 is by far the widest, so its programs span from low-major all the
# way to blue-blood. A conference is mapped into its division's band (no multiplier), then
# the blue-blood school bump nudges a program toward the top of the band.
# D4's range was the lowest tiny band; widened (owner rule 2027-07) so the academic
# school bumps (Williams/Amherst/CMS…) actually register and position D4's scholarship
# budget (3-8). It overlaps D3 and brushes D2's floor at the top — D4 is differentiated
# from them by the scholarship economy + academic gate, not by a lower prestige clamp.
DIVISION_PRESTIGE_RANGE = {"D1": (0.40, 0.97), "D2": (0.20, 0.30),
                           "D3": (0.10, 0.20), "D4": (0.08, 0.20)}
_CONF_PRESTIGE_REF = {"D1": (0.34, 0.84), "D2": (0.35, 0.62),
                      "D3": (0.35, 0.63), "D4": (0.40, 0.63)}


def _prestige_with_prior(school: str, conf_prior: float, division: str) -> float:
    """Per-school prestige: the conference prior placed within the division's prestige
    band, plus the school's blue-blood bump. Used both for the base value and when a
    conference prestige override shifts the whole league."""
    lo, hi = DIVISION_PRESTIGE_RANGE.get(division, (0.20, 0.30))
    clo, chi = _CONF_PRESTIGE_REF.get(division, (0.34, 0.82))
    span = hi - lo
    cf = max(0.0, min(1.0, (conf_prior - clo) / (chi - clo))) if chi > clo else 0.5
    # conference sets ~82% of the band; the blue-blood bump adds the top slice.
    p = lo + cf * span * 0.82 + min(PRESTIGE_SCHOOLS.get(school, 0.0), 0.20) / 0.20 * span * 0.18
    return max(lo, min(hi, p))


# D3 conferences this academic (NESCAC/Centennial/SCIAC-tier) punch above their athletic
# division as a recruiting draw — brand + classroom pulls like a small D1.
ACADEMIC_D3_LIFT = 0.80


def _prestige(school: str, conf_abbr: str, division: str) -> float:
    p = _prestige_with_prior(school, conf_prestige(conf_abbr, division), division)
    # The academic-elite conferences keep their brand+classroom recruiting draw
    # whether they sit in D3 or the new academic-first D4 — a NESCAC-tier school
    # pulls like a small D1 either way, even with athletics de-emphasized.
    if division in ("D3", "D4"):
        ap = _academic_prior(conf_abbr, division)
        if ap >= ACADEMIC_D3_LIFT:
            # lift the academic-elite D3 conferences out of the band, scaled by how
            # academic they are: 0.80 -> 0.26 (just clears a low-major D1), 0.99 -> 0.42.
            p = max(p, 0.26 + (ap - ACADEMIC_D3_LIFT) / (0.99 - ACADEMIC_D3_LIFT) * 0.16)
    return p


def _academic_prior(conf_abbr: str, division: str) -> float:
    """The default academic prior for a conference (before per-school flagships)."""
    if conf_abbr in ACADEMIC_CONF:
        return ACADEMIC_CONF[conf_abbr]
    # D4 is the academic-first tier, so its default prior sits a touch above D3.
    return {"D1": 0.55, "D2": 0.48, "D3": 0.62, "D4": 0.66}.get(division, 0.55)


def _academics_with_prior(school: str, conf_prior: float, division: str) -> float:
    """Per-school academics from a conference academic prior. Academic flagships
    (ACADEMIC_SCHOOLS) keep their listed profile; everyone else tracks the prior,
    with a small deterministic spread so peers aren't identical."""
    a = ACADEMIC_SCHOOLS.get(school, conf_prior)
    jitter = (_stable_seed(f"acad|{school}") % 1000) / 1000.0 - 0.5
    return max(0.20, min(0.99, a + jitter * 0.06))


def _academics(school: str, conf_abbr: str, division: str) -> float:
    return _academics_with_prior(school, _academic_prior(conf_abbr, division), division)


def _facilities(school: str, conf_abbr: str, division: str) -> float:
    """A plain 0..1 facilities grade — tracks prestige with per-school spread."""
    pres = _prestige(school, conf_abbr, division)
    jitter = (_stable_seed(f"fac|{school}") % 1000) / 1000.0 - 0.5
    return max(0.20, min(0.97, 0.30 + 0.55 * pres + 0.30 * jitter))


# --------------------------------------------------------------------------
# Geography — real campus locations (data/ncaa/locations.json, researched per
# school). State → coarse region drives recruiting proximity and cross-division
# scheduling (nearby schools across classifications can meet).
# --------------------------------------------------------------------------
STATE_REGION = {
    # Northeast
    "ME": "NE", "NH": "NE", "VT": "NE", "MA": "NE", "RI": "NE", "CT": "NE",
    # Mid-Atlantic
    "NY": "MATL", "NJ": "MATL", "PA": "MATL", "MD": "MATL", "DE": "MATL", "DC": "MATL",
    # Southeast
    "VA": "SE", "WV": "SE", "NC": "SE", "SC": "SE", "GA": "SE", "FL": "SE",
    "KY": "SE", "TN": "SE", "AL": "SE", "MS": "SE",
    # Midwest
    "OH": "MW", "MI": "MW", "IN": "MW", "IL": "MW", "WI": "MW", "MN": "MW",
    "IA": "MW", "MO": "MW", "ND": "MW", "SD": "MW", "NE": "MW", "KS": "MW",
    # South Central
    "TX": "SC", "OK": "SC", "AR": "SC", "LA": "SC",
    # Mountain / West
    "CO": "MTN", "UT": "MTN", "NV": "MTN", "AZ": "MTN", "NM": "MTN",
    "MT": "MTN", "ID": "MTN", "WY": "MTN",
    # Pacific ("JF" = Jefferson, the fictional state between Oregon and California —
    # putting it in a real region is what gives its recruits the ordinary
    # homecooking pull toward western programs, and lets `towns_in_region("W")`
    # offer Jefferson towns to any western program's base roster. It deliberately
    # gets NO entry in SCHOOL_LOCAL_TERRITORY below: that table is a substitute for
    # programs whose state has no region at all, and stacking it here would let
    # Jefferson colleges hoard their own state.)
    "CA": "W", "OR": "W", "WA": "W", "AK": "W", "HI": "W", "BC": "W", "JF": "W",
}
# Adjacent regions (share a meaningful border) → a mid proximity bump.
REGION_ADJACENT = {
    "NE": {"MATL"}, "MATL": {"NE", "SE", "MW"}, "SE": {"MATL", "MW", "SC"},
    "MW": {"MATL", "SE", "SC", "MTN"}, "SC": {"SE", "MW", "MTN"},
    "MTN": {"MW", "SC", "W"}, "W": {"MTN"},
}

_LOCATIONS: dict | None = None


def _locations() -> dict:
    global _LOCATIONS
    if _LOCATIONS is None:
        path = os.path.join(_DATA_DIR, "locations.json")
        try:
            with open(path, encoding="utf-8") as fh:
                _LOCATIONS = json.load(fh).get("schools", {})
        except FileNotFoundError:
            _LOCATIONS = {}
    return _LOCATIONS


def location(school: str) -> tuple[str, str, str]:
    """(city, state, region) for a school; ('', '', '') if unknown."""
    loc = _locations().get(school)
    if not loc:
        return "", "", ""
    state = loc.get("state", "")
    return loc.get("city", ""), state, STATE_REGION.get(state, "")


_CITIES_BY_STATE: dict | None = None


def cities_by_state() -> dict[str, list[str]]:
    """{state-abbr: [real city, ...]} from the researched campus-location database —
    the real (city, state) pairs, so a hometown's city actually belongs to its state."""
    global _CITIES_BY_STATE
    if _CITIES_BY_STATE is None:
        out: dict[str, list[str]] = {}
        for loc in _locations().values():
            city, state = loc.get("city"), loc.get("state")
            if city and state:
                lst = out.setdefault(state, [])
                if city not in lst:
                    lst.append(city)
        _CITIES_BY_STATE = out
    return _CITIES_BY_STATE


def cities_in_state(state_abbr: str) -> list[str]:
    """Real cities located in `state_abbr` (USPS), empty if none on file."""
    return cities_by_state().get(state_abbr, [])


_REGION_TOWNS_CACHE: dict = {}


def towns_in_region(region: str) -> list[tuple[str, str]]:
    """All (city, state) home-town options whose state falls in `region` — used to
    bias a program's DOMESTIC recruits toward its own backyard. Draws from the
    expansive per-state city pool (generators `hometowns.json` `us_states`, ~1.5k
    real towns) so a program's local players span its whole region rather than a
    handful of campus towns; the researched campus cities are merged in too. Empty
    when the region is unknown or has no city pool (caller then falls back to
    nationwide). Order is deterministic (both sources iterate in a stable order).

    Cached per region — it's called once per program during a full roster build
    (`prime`), and the source pools never change within a process."""
    if not region:
        return []
    if region in _REGION_TOWNS_CACHE:
        return _REGION_TOWNS_CACHE[region]
    from generators.flavor import _load_us_states
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str]] = []
    for source in (_load_us_states(), cities_by_state()):
        for st, cities in source.items():
            if STATE_REGION.get(st) != region:
                continue
            for c in cities:
                pair = (c, st)
                if c and pair not in seen:
                    seen.add(pair)
                    out.append(pair)
    _REGION_TOWNS_CACHE[region] = out
    return out


def region_weights_for(weights: dict, division: str, gender: str,
                       prestige: float, academics: float, coach_intl: float = 1.0) -> dict:
    """The name-picker region mix for a program: the world band mix with its
    domestic ('us') weight reset so the international fraction matches
    `recruiting.intl_share_for(division, gender, prestige, academics)`, then nudged
    by the program's coach (`coach_intl`). Non-US regions keep their relative
    proportions, scaled to fill the international share. Returns a new dict."""
    from . import worldconfig
    from .recruiting import intl_share_for
    share = intl_share_for(division, gender, prestige, academics)
    share = max(0.0, min(0.95, share * float(coach_intl)))   # coach dice-roll push
    return worldconfig.with_domestic(weights, share)


# A few programs recruit ONE foreign territory as essentially their home pipeline
# rather than the general international band — a heavy (not exclusive) tilt to a
# single nation, overriding the level-based mix. (school -> (region_id, intl_share)).
# See docs/AAR-recruit-territory-israel-canada.md.
#   • Yeshiva — the NYC Modern-Orthodox university; Israel is its natural pipeline.
#   • Simon Fraser — the lone NCAA member in Canada (Burnaby, BC), so Canadian.
SCHOOL_RECRUIT_TERRITORY = {
    "Yeshiva": ("israel", 0.65),
    "Simon Fraser": ("canada", 0.70),
}

# Programs on an island territory or a remote state recruit their OWN backyard
# first — a local kid is far likelier to stay and play at the island/state school
# than leave for the mainland (and mainland kids rarely go the other way). A
# curated, heavy-but-not-exclusive LOCAL tilt: (school -> (USPS state/territory,
# local share)). PR/USVI/Guam locals also carry the territory dual flag; PR names
# skew Latin, Guam names Chamorro. Alaska is favored but lower — the in-state
# junior pool is thin, so most of an Alaska roster still comes from the mainland.
# See docs/AAR-us-state-allocation-guam.md for the territory/name plumbing.
SCHOOL_LOCAL_TERRITORY = {
    "Puerto Rico-Bayamón":     ("PR", 0.85),
    "Puerto Rico-Cayey":       ("PR", 0.85),
    "Puerto Rico-Mayagüez":    ("PR", 0.85),
    "Puerto Rico-Río Piedras": ("PR", 0.85),
    "Virgin Islands":          ("VI", 0.80),
    "Guam":                    ("GU", 0.85),
    "Alaska Anchorage":        ("AK", 0.45),
    "Alaska Fairbanks":        ("AK", 0.45),
}
_TERRITORY_FLAG = {"PR", "VI", "GU"}   # US territories that carry a dual flag


# ---------------------------------------------------------------------------
# Federal service academies — US CITIZENS ONLY (owner rule 2026-07)
# ---------------------------------------------------------------------------
# An appointment to a US service academy (and the USMMA) requires US citizenship,
# so these five programs are 100% American FOREVER — no international player may
# ever reach one, through ANY pipeline: the year-0 base roster, the recruiting
# drip, the pre-season/fall portals, the year-end transfer portal, the coach
# carousel, pro free agents, or walk-on fill. This is a HARD gate, not a weight:
# do not "balance" it with a low international share.
# NOT the state senior military colleges (The Citadel, VMI): those are ordinary
# universities that do enroll international students, so they are deliberately
# absent. See docs/AAR-service-academy-us-only-rosters.md.
SERVICE_ACADEMIES = frozenset({
    "Air Force",         # USAFA
    "Army",              # USMA (West Point)
    "Coast Guard",       # USCGA
    "Merchant Marine",   # USMMA (Kings Point)
    "Navy",              # USNA (Annapolis)
})
_DOMESTIC_COUNTRIES = {"US", "USA", "United States", ""}
# US territories: their people are US citizens (American Samoa: US nationals), so
# they are domestic for the service-academy gate and the international roster cap.
# Some generators still emit a bare territory code as the player's country (a
# Puerto Rican drawn from the Latin America mix, an American Samoan from the
# Pacific Islands mix) instead of US + secondary flag; this catches both shapes.
US_TERRITORIES = frozenset({"PR", "VI", "GU", "AS", "MP"})


def us_only_program(school: str) -> bool:
    """Whether `school` may roster US citizens ONLY (a federal service academy)."""
    return school in SERVICE_ACADEMIES


def is_domestic_player(player) -> bool:
    """Whether a player counts as American. Prefers the `domestic` flag that
    `generate_prospect` wires from the nation, falling back to the country code
    (so a bare/partial Prospect still classifies). Every US territory (PR, USVI,
    Guam, American Samoa, N. Mariana Is.) is domestic, whether the player carries
    US + a territory flag or the bare territory code."""
    if getattr(player, "domestic", False):
        return True
    country = str(getattr(player, "country", "") or "")
    return country in _DOMESTIC_COUNTRIES or country in US_TERRITORIES


def admits_nationality(school: str, player) -> bool:
    """Whether `school` is allowed to roster `player` at all. False ONLY for a
    non-US player at a service academy — every other program admits anyone."""
    return not us_only_program(school) or is_domestic_player(player)


def blocked_schools_for(player) -> frozenset:
    """The set of programs `player` can never join on citizenship grounds — the
    service academies for an international, empty for an American. Handy as an
    `exclude`/`avoid` set in the placement engines (portals, normalize)."""
    return frozenset() if is_domestic_player(player) else SERVICE_ACADEMIES


# ---------------------------------------------------------------------------
# International roster cap (owner request 2026-12, worldconfig.intl_cap_*)
# ---------------------------------------------------------------------------
# A per-save, switchable limit on the share of a roster that may be international
# (modelled on the Protect College Sports Act's 20%). `share` is None when the cap
# is off — every helper then admits everyone, so a save with the switch off takes
# exactly the old paths. Callers resolve the share ONCE (worldconfig.
# active_intl_cap) and pass it down.
_NO_LIMIT = 10 ** 6


def intl_limit(roster_size: int, share: float | None) -> int:
    """Most international players a roster of `roster_size` may carry: the share
    rounded DOWN, but never below one while the cap is above zero (the law's
    "fewer than 10 players → one" rule, generalised)."""
    if share is None:
        return _NO_LIMIT
    if share <= 0.0:
        return 0
    return max(1, int(share * max(0, roster_size) + 1e-9))


def intl_count(roster) -> int:
    """International players on a roster."""
    return sum(1 for q in roster if not is_domestic_player(q))


def cap_admits(roster, player, share: float | None, *, n_intl: int | None = None) -> bool:
    """Whether adding `player` keeps `roster` within the international cap. Always
    True for an American or with the cap off. `n_intl` lets a caller that tracks
    counts incrementally skip the recount."""
    if share is None or is_domestic_player(player):
        return True
    n = intl_count(roster) if n_intl is None else n_intl
    return n + 1 <= intl_limit(len(roster) + 1, share)


def region_proximity(region_a: str, region_b: str) -> float:
    """0..1 closeness of two regions: same=1, adjacent=0.5, else 0."""
    if not region_a or not region_b:
        return 0.0
    if region_a == region_b:
        return 1.0
    return 0.5 if region_b in REGION_ADJACENT.get(region_a, ()) else 0.0


@dataclass
class Program:
    school: str
    conf: str
    conf_abbr: str
    division: str
    gender: str
    abbr: str
    color: str
    strength: float
    prestige: float = 0.50
    academics: float = 0.50
    facilities: float = 0.50
    city: str = ""              # real campus location (data/ncaa/locations.json)
    state: str = ""
    region: str = ""            # coarse region (STATE_REGION) for recruiting proximity
    autobid: bool = True

    @property
    def key(self) -> str:
        return f"{self.school}|{self.division}|{self.gender}"

    @property
    def location(self) -> str:
        return f"{self.city}, {self.state}" if self.city else ""


@dataclass
class Division:
    division: str
    gender: str
    programs: list[Program] = field(default_factory=list)
    conferences: dict[str, list[Program]] = field(default_factory=dict)

    def by_school(self, school: str) -> Program | None:
        return next((p for p in self.programs if p.school == school), None)


def crest(school: str) -> tuple[str, str]:
    """(abbr, color) for a school - real override or deterministic fallback."""
    if school in SCHOOL_META:
        return SCHOOL_META[school]
    abbr = "".join(w[0] for w in school.split()[:4]).upper() or school[:3].upper()
    hue = (sum(ord(c) for c in school) * 47) % 360
    return abbr, f"oklch(0.52 0.13 {hue})"


def _stable_seed(value: str) -> int:
    return int.from_bytes(hashlib.blake2s(value.encode("utf-8"), digest_size=8).digest(), "big")


def _latent_strength(school: str, conf_abbr: str, gender: str, division: str) -> float:
    # Mean tracks the (fixed) conference prestige prior; the draw is salted by the
    # active league so a program's on-court strength varies per New League within
    # its prestige-derived range, while the prestige baselines stay constant.
    prior = conf_prestige(conf_abbr, division)
    rng = random.Random(f"{WORLD_SALT}|{school}|{conf_abbr}|{gender}|{division}|{SEASON_SEED}")
    # Tight within-conference draw: programs cluster near their conference prior so
    # the top of the field stays a tight band (the best college #1s are all ~UTR 14,
    # not spread to pro level). Variety between similar players comes from the STR
    # rating's decimals through play, not from big talent gaps.
    return max(0.12, min(0.95, rng.gauss(prior, 0.06)))


def load_division(division: str, gender: str) -> Division:
    """Load a division x gender universe from data/ncaa/<div>_<gender>.json."""
    path = os.path.join(_DATA_DIR, f"{division.lower()}_{gender.lower()}.json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    div = Division(division=division, gender=gender)
    for c in data.get("conferences", []):
        abbr = c.get("abbr", c["name"][:4].upper())
        members: list[Program] = []
        for school in c.get("teams", []):
            cab, color = crest(school)
            city, state, region = location(school)
            members.append(Program(
                school=school, conf=c["name"], conf_abbr=abbr,
                division=division, gender=gender, abbr=cab, color=color,
                strength=_latent_strength(school, abbr, gender, division),
                prestige=_prestige(school, abbr, division),
                academics=_academics(school, abbr, division),
                facilities=_facilities(school, abbr, division),
                city=city, state=state, region=region,
                autobid=bool(c.get("autobid", True)),
            ))
        div.conferences[c["name"]] = members
        div.programs.extend(members)
    # Editor ratings overrides (recruiting levers only — on-court strength is
    # left untouched). Conference-level priors shift a whole league first
    # (preserving each school's relative bump); per-team overrides then win.
    try:
        from . import overrides
        # Dynamic prestige momentum: the YoY drift earned by on-court over/under-
        # performance (recomputed at each world rollover). Added to the base, clamped
        # to the division band — so a program that keeps beating its prestige climbs
        # (and recruits up a tier) while a sliding one falls. Editor pins below still win.
        mom = overrides.get_prestige_momentum()
        if mom:
            plo, phi = DIVISION_PRESTIGE_RANGE.get(division, (0.20, 0.97))
            for p in div.programs:
                m = mom.get((p.school, p.gender), 0.0)
                if m:
                    p.prestige = max(plo, min(phi, p.prestige + m))
        conf_pres = overrides.get_conf_prestige()
        conf_acad = overrides.get_conf_academics()
        if conf_pres or conf_acad:
            for p in div.programs:
                if p.conf in conf_pres:
                    p.prestige = _prestige_with_prior(p.school, conf_pres[p.conf], p.division)
                if p.conf in conf_acad:
                    p.academics = _academics_with_prior(p.school, conf_acad[p.conf], p.division)
        pres = overrides.get_prestige()
        acad = overrides.get_academics()
        if pres or acad:
            for p in div.programs:
                if p.school in pres:
                    p.prestige = pres[p.school]
                if p.school in acad:
                    p.academics = acad[p.school]
    except Exception:
        pass
    return div


ROSTER_SIZE = 8             # legacy default; real capacity is per-division (roster_cap)
SCHOLARSHIP_SLOTS = 6        # top of the roster carry scholarships; the rest are walk-ons
CLASS_YEARS = ["Fr", "So", "Jr", "Sr"]

# Max roster size by division — funded core + walk-on depth. D1/D2 fill walk-on slots
# ONLY from the recruiting pool (never auto-generated); D3/D4 may auto-generate
# walk-ons. Lets programs carry more of the pool so good players don't go unsigned.
ROSTER_CAP = {"D1": 12, "D2": 10, "D3": 16, "D4": 16}


def roster_cap(division: str) -> int:
    """Max roster size for a division (funded core + walk-on slots)."""
    return ROSTER_CAP.get(division, ROSTER_SIZE)


def autogen_walkons(division: str) -> bool:
    """Whether the game may auto-generate walk-ons to fill a roster. D1/D2 fill walk-on
    depth from the recruiting pool only; D3/D4 may synthesize walk-ons."""
    return division in ("D3", "D4")


# --- Recruiting geography flavor: warm-weather + big-city appeal ------------------
# A MARGINAL recruiting tiebreak (owner rule 2027-07): programs in warm states or big
# metros get a small edge for recruits who prefer that — never overriding prestige,
# just advantaging bigger/warmer places when programs are otherwise a wash. It can pull
# a recruit AWAY from home too (a warm-preferring kid from a cold state leans south).
WARM_STATES = {"FL", "CA", "TX", "AZ", "GA", "NC", "SC", "LA", "MS", "AL",
               "HI", "NV", "NM", "TN"}
# Campus cities that ARE a major US metro (largest ~35 cities). Programs literally in
# one read as "big city"; suburban/college-town campuses do not.
BIG_METRO_CITIES = {
    "New York", "Los Angeles", "Chicago", "Houston", "Phoenix", "Philadelphia",
    "San Antonio", "San Diego", "Dallas", "San Jose", "Austin", "Jacksonville",
    "Fort Worth", "Columbus", "Charlotte", "Indianapolis", "San Francisco",
    "Seattle", "Denver", "Washington", "Boston", "Nashville", "Baltimore",
    "Portland", "Las Vegas", "Detroit", "Memphis", "Louisville", "Milwaukee",
    "Atlanta", "Miami", "Minneapolis", "New Orleans", "Cleveland", "Pittsburgh",
    "Cincinnati", "Kansas City", "Sacramento", "Tampa", "St. Louis", "Oakland",
    # Jefferson's metros. The list's real floor is ~Oakland (440k); these clear it
    # on the state's own gazetteer (Port Veles 1.2M, Belmonte 1.1M, Belyakov 950k,
    # San Borondón 850k, Ashbury 470k and the state capital).
    "Port Veles", "Belmonte", "Belyakov", "San Borondón", "Ashbury",
}


def program_geo_flags(program) -> tuple[bool, bool]:
    """(warm_state, big_city) recruiting-appeal flags for a program."""
    warm = (getattr(program, "state", "") or "").strip().upper() in WARM_STATES
    big = (getattr(program, "city", "") or "").strip() in BIG_METRO_CITIES
    return warm, big


# --- Talent calibration (grade units, 20-80) -----------------------------------
# Visible college ability (after class-scaled development) should land in
# realistic UTR-equivalent STR bands per division x gender: D1 > D2 > D3, men a
# ~2.6-UTR ceiling above women, dense within a flight. The grade clamp (80) and
# overall_to_str ceiling (57) act as the governor — even the best sit near, but
# rarely at, the top of the band.
# Per (division, gender): (talent-grade mean at MEDIAN program strength, spread
# across program tiers). Men sit a ceiling above women, and the women's pools use
# a flatter spread so their distribution is *compressed* (lower top, not merely
# shifted) — mirroring real UTR, where the women's band is both lower and tighter
# than the men's. D1 > D2 > D3.
# (base, spread): a program's roster talent mean = base + spread*(strength-0.5)
# on the 20-80 scouting scale.
#  • spread is WIDE so tiers spread across the whole scale instead of bunching at
#    the top — elite programs push toward 80, weak ones drop into the 30s/40s.
#  • bases are spaced so the divisions stack: D1 sits up high, D2 in the middle,
#    D3 down low (using the bottom of the scale the old calibration never touched).
# (base, spread): roster talent mean = base + spread*(strength-0.5) on the 20-80
# scouting scale. Calibrated against UTR (grade 20≈UTR 1.0, grade 80≈UTR 16.5;
# ~0.26 UTR per grade pt). UTR 16.5 is Grand Slam level, so COLLEGE NEVER REACHES
# THE TOP: elite D1 #1s land ~UTR 13-14, and the bottom (average D3 / a bad D2)
# sits at ~UTR 3-4. Team means: D1 ~UTR 6-13, D2 ~4-9, D3 ~3-7. Divisions overlap
# at the edges the way they really do. Individual players are drawn around the
# team mean, so a power program's #1 can poke toward UTR 14 without anyone hitting
# the pro ceiling.
# Talent-boost redesign: bases lifted and spreads COMPRESSED so rosters cluster (the
# floor rises, better lower-div programs reach UTR 8-10 while the average sits 4-7) and
# divisions overlap heavily instead of stacking. D1/D2 rosters are built by the recruiting
# star plan (recruit_economy.TIERS), so these mainly drive D3/D4 rosters + program levels.
_TALENT = {
    ("D1", "men"):   (60.0, 16.0), ("D1", "women"): (52.0, 14.0),
    ("D2", "men"):   (50.0, 24.0), ("D2", "women"): (43.0, 20.0),
    # D3 is the widest-variety, lowest-floor tier (owner rule 2027-07): the base + spread
    # give it the broadest range AND the weakest pool players — the leftovers after D2
    # absorbs and D4 admits its academics. D3/D4 rosters are the ones _talent_mean drives
    # directly; D4 is now built by the star-plan (like D1/D2), so its band only sets the
    # radar level (level_cal), lifted between D3 and D2 so top D4 reads near a D1 walk-on.
    ("D3", "men"):   (39.0, 27.0), ("D3", "women"): (33.0, 23.0),
    ("D4", "men"):   (46.0, 22.0), ("D4", "women"): (40.0, 20.0),
}
# Walk-on PERSONAS — the talent band a roster-floor filler is drawn from, per
# division x gender. Explicit rather than derived (it used to be "the division mean
# minus 8"), because a walk-on is a known quantity: clearly below that tier's
# recruited core, never a phantom blue-chip, and scaled so a D1 walk-on is a
# different animal from a D3 one. These are the players who guarantee a program can
# always field the six a dual needs.
WALKON_BAND = {
    ("D1", "men"):   (40.0, 50.0), ("D1", "women"): (34.0, 44.0),
    ("D2", "men"):   (34.0, 44.0), ("D2", "women"): (29.0, 38.0),
    ("D3", "men"):   (26.0, 36.0), ("D3", "women"): (23.0, 31.0),
    ("D4", "men"):   (32.0, 42.0), ("D4", "women"): (28.0, 37.0),
}


def walkon_talent(division: str, gender: str, rng) -> float:
    """A walk-on persona's talent, inside its division x gender band."""
    lo, hi = WALKON_BAND.get((division, gender), (28.0, 38.0))
    return rng.uniform(lo, hi)


# College players are largely developed; class year scales how much of the
# ceiling is realized (freshmen keep headroom to grow year over year).
_CLASS_MATURITY = {"Fr": (0.83, 0.90), "So": (0.87, 0.93),
                   "Jr": (0.90, 0.96), "Sr": (0.93, 0.99)}


# A roster's admissions profile tracks the PROGRAM's academics (owner rule 2027-07):
# high-academic programs (Ivies, Stanford, MIT, elite LACs) pull their players' test
# scores up; low-academic programs sit a bit below the ~SAT 1200 (index 79) population
# center. Center = 79 + (academics − 0.5) × ACADEMIC_TILT, so academics 0.99 → ~index 90
# (~SAT 1420) and 0.30 → ~index 74 (~SAT 1110). Applies to every division; the D4 gate
# floor then layers on top.
ACADEMIC_TILT = 22.0
_ACADEMIC_INTL_SHIFT = 2.0     # internationals sit a touch below their US peers


def _talent_mean(strength: float, division: str, gender: str) -> float:
    """Program strength + division + gender → a roster talent-grade mean."""
    base, spread = _TALENT.get((division, gender), (60.0, 22.0))
    return max(24.0, min(80.0, base + spread * (strength - 0.5)))


def _talent_from_strength(strength: float, division: str = "D1", gender: str = "men") -> float:
    """Back-compat alias for `_talent_mean` (callers should pass the program's
    division/gender so recruit + transfer talent stay on the same calibrated
    scale as rosters)."""
    return _talent_mean(strength, division, gender)


def program_level_caliber(strength: float, division: str, gender: str) -> float:
    """A program's level on the 0..1 CALIBER scale, for the division radar
    (`recruit_economy.program_level_floor`). ‼️ Passed through the same ceiling
    compression as every generation feed (owner rule 2026-08,
    `development.compress_talent`) — the radar's floor and the recruits it
    gates live on ONE scale, so a compressed pool measured against an
    uncompressed level would leave the bottom of every board unsigned (this
    happened: the everyone-signs rate slipped 95→93% before this helper
    existed). Compression here only; `_talent_mean` itself must stay raw —
    rosters compress at the DRAW, and compressing the mean too would
    double-compress them."""
    from .development import compress_talent
    t = compress_talent(_talent_mean(strength, division, gender), gender)
    return max(0.0, min(1.0, (t - 20.0) / 60.0))


def _pick_gender(g: str) -> str:
    return "male" if g == "men" else "female" if g == "women" else g


_roster_cache: dict[str, list] = {}
_squad_cache: dict[str, Team] = {}
_eff_cache: dict[str, list] = {}             # roster AFTER editor overrides
_index_cache: dict[str, object] = {}         # pid -> base Prospect, across all universes

# Every division×gender universe — used to build the global pid→player index so
# the editor can move a player from ANY program to ANY other.
UNIVERSE_PAIRS = [("D1", "men"), ("D1", "women"), ("D2", "men"),
                  ("D2", "women"), ("D3", "men"), ("D3", "women"),
                  ("D4", "men"), ("D4", "women")]


def reset_caches() -> None:
    """Clear roster/squad caches — required when a League mutates rosters or the
    editor changes an override."""
    _roster_cache.clear()
    _squad_cache.clear()
    _eff_cache.clear()
    _index_cache.clear()


def reset_effective() -> None:
    """Clear ONLY the override/effective layer — the base roster generation
    (`_roster_cache`) and global pid index (`_index_cache`) survive. This is all a
    lineup/doubles pin needs: it reorders one team's ladder (re-derived cheaply from
    the intact base) and never changes any player, rating, or team composition.
    Clearing the base caches instead (via `reset_caches`) forces the whole world's
    ~8s roster REGENERATION on the next uncached access — the lineup-save stall.
    See docs/AAR-cache-invalidation-scope-lineup-stall.md."""
    _eff_cache.clear()
    _squad_cache.clear()


def _base_roster(p: Program):
    """Deterministic roster of persistent Prospects for a program (cached),
    sorted best → worst (the ladder). Talent prior tracks program strength;
    class years distributed Fr–Sr; top-6 scholarship / rest walk-ons; stable
    pids. Each Prospect carries the full rich attribute model. This is the
    un-edited base — `build_roster` layers editor overrides on top."""
    if p.key in _roster_cache:
        return _roster_cache[p.key]
    from generators import make_name_picker
    from .development import generate_prospect, make_pid
    from . import worldconfig
    from .recruiting import LOCAL_REGION_TARGET
    seed = _stable_seed(f"{WORLD_SALT}|{p.key}") & 0xFFFFFFFF
    rng = random.Random(seed)
    # Nationality mix is set by program LEVEL: the international share tracks the
    # division + prestige (D1 recruits the world, D3 is almost entirely domestic),
    # and the domestic recruits then lean toward the program's own region. Past
    # year 0 the recruiting sim takes over.
    from . import coaches
    _coach_intl = coaches.program_coach(p.school).intl_lean if p.school else 1.0
    _terr = SCHOOL_RECRUIT_TERRITORY.get(p.school)
    if us_only_program(p.school):
        # Service academy: US citizens only, so the level-based international share
        # never applies — the whole roster draws from the domestic name pool.
        _rweights = {"us": 1.0}
    elif _terr:
        # A single-nation home pipeline (e.g. Yeshiva⇄Israel, Simon Fraser⇄Canada):
        # heavy but not exclusive, the rest domestic.
        _region, _share = _terr
        _rweights = {"us": max(0.0, 1.0 - _share), _region: _share}
    else:
        _rweights = region_weights_for(worldconfig.region_weights(), p.division,
                                       p.gender, p.prestige, p.academics, _coach_intl)
    name_fn = make_name_picker(random.Random(seed ^ 0x5EED),
                               gender=_pick_gender(p.gender), region_weights=_rweights)
    region_towns = towns_in_region(p.region)
    town_rng = random.Random(seed ^ 0xC17)
    # Island/remote-state home tilt: a share of this program's roster are LOCAL kids
    # from its own territory/state — real in-territory hometown, matching name style
    # (Latin for PR, Chamorro for Guam, US otherwise), and the territory dual flag.
    _local = SCHOOL_LOCAL_TERRITORY.get(p.school)
    _local_rng = random.Random(seed ^ 0x10CA1)
    if _local:
        _local_abbr, _local_share = _local
        _lregion = ({"PR": "latin_america", "GU": "guam"}.get(_local_abbr, "us"))
        _local_name = make_name_picker(random.Random(seed ^ 0x10CA1E),
                                       gender=_pick_gender(p.gender),
                                       region_weights={_lregion: 1.0})
    # D1/D2/D4 rosters are built by the recruiting budget economy — a program lands
    # the star tiers its budget + prestige can attract, so talent clusters at the
    # programs that can pay. D4 joined the economy (owner rule 2027-07): it funds a
    # 3-8 budget like D1/D2 but ADMITS only recruits above its per-program academic
    # gate (below). D3 has no athletic money: it stays on the fit/academics-driven
    # talent prior (conf strength), with a thin gem allocation for its very top.
    from . import recruit_economy
    use_budget = p.division in ("D1", "D2", "D4")
    cap = roster_cap(p.division)            # D1 12 · D2 10 · D3/D4 16
    funded = scholarships.slots(p)          # full funding = more funded spots to spend budget on
    # A funded D3 (top-prestige program) gets a thin 1-3 budget on top of its
    # conf-strength baseline — it LIFTS the few slots where it lands a real recruit
    # tier (the academic "hidden gems"), leaving the rest at baseline.
    d3_gem = (not use_budget and p.division == "D3"
              and recruit_economy.program_budget(p, WORLD_SALT) > 0.0)
    star_plan = recruit_economy.roster_star_plan(p, WORLD_SALT,
                                                 roster_size=cap,
                                                 schol_slots=funded) if (use_budget or d3_gem) else None
    # D4's admissions gate: every generated D4 player must clear the program's minimum
    # test score, so a D4 roster is academically self-consistent (and the visible SAT
    # scores read right). Year-0 build → year 0.
    d4_min = recruit_economy.d4_academic_min(p, 0, WORLD_SALT) if p.division == "D4" else None
    tmean = _talent_mean(p.strength, p.division, p.gender)
    from generators import roll_us_hometown, roll_high_school
    roster = []
    for i in range(cap):
        cls = CLASS_YEARS[i % len(CLASS_YEARS)]
        # A local kid displaces the level-based nationality draw for this slot.
        local_kid = _local is not None and _local_rng.random() < _local_share
        if local_kid:
            name, country = _local_name()[0], "US"
        else:
            name, country = name_fn()
        if use_budget:
            talent = recruit_economy.tier_grade(star_plan[i], p.gender, rng)
        else:
            talent = max(24.0, min(80.0, rng.gauss(tmean, 2.5)))    # tight: dense lineups
            if d3_gem:                                              # budget lifts only the gem slots
                gem = recruit_economy.tier_grade(star_plan[i], p.gender, rng)
                talent = max(talent, gem)
        domestic = country in ("US", "USA", "United States", "")
        # Ceiling compression (owner rule 2026-08, development.compress_talent) —
        # applied at the ONE point both talent paths (the star-plan tier grade
        # and the gauss around the program mean) flow through, so the year-0
        # college build shares the same ceiling law as the recruit pool that
        # replaces it season by season. Keyed on the pid's identity.
        from .development import compress_talent, trim_prospect_ceiling
        elite_key = ("college-elite", WORLD_SALT, p.key, i)
        talent = compress_talent(talent, p.gender, key=elite_key)
        town_pool = (region_towns if domestic and region_towns and not local_kid
                     and town_rng.random() < LOCAL_REGION_TARGET else None)
        pr = generate_prospect(rng, name, country, gender=_pick_gender(p.gender),
                               talent=talent, pid=make_pid(WORLD_SALT, p.key, i),
                               maturity_range=_CLASS_MATURITY.get(cls, (0.86, 0.98)),
                               town_pool=town_pool)
        trim_prospect_ceiling(pr, p.gender, key=elite_key)
        pr.class_year = cls
        # Test score tracks the program's academics (Ivies/top-D1/elite LACs pull up).
        acad_center = 79.0 + (p.academics - 0.5) * ACADEMIC_TILT
        if not domestic:
            acad_center -= _ACADEMIC_INTL_SHIFT
        pr.academic_rating = int(max(59, min(99, rng.gauss(acad_center, 6.5))))
        if d4_min is not None and pr.academic_rating < d4_min:
            # D4 admits only above its gate: lift a below-gate draw into [gate, gate+7]
            # so the roster stays academically self-consistent with a realistic spread.
            pr.academic_rating = int(min(99, round(d4_min) + rng.randint(0, 7)))
        # hometown / high_school / domestic are wired by generate_prospect from
        # the player's nation (real city pools + flags), so no synthetic override —
        # EXCEPT local territory/state kids, whose in-territory home we set here.
        if local_kid:
            city = roll_us_hometown(_local_abbr, rng)
            if city:
                pr.hometown = f"{city}, {_local_abbr}"
                pr.high_school = roll_high_school("US", rng, state=_local_abbr, home_city=city)
            pr.region = _local_abbr
            pr.domestic = True
            if _local_abbr in _TERRITORY_FLAG:      # PR/USVI/Guam dual flag
                pr.secondary_country = _local_abbr
        roster.append(pr)
    roster.sort(key=lambda pr: pr.current_overall(), reverse=True)
    # Funded headcount varies by classification (app.scholarships); the
    # equivalency split + display fractions layer on top (app.economy).
    from app import economy
    economy.allocate_scholarships(roster, p.division, p.gender, scholarship_slots=funded)
    _roster_cache[p.key] = roster
    return roster


def _global_index() -> dict:
    """pid → base Prospect, over every program in every universe. Lets the editor
    pull a moved-in player by pid regardless of their original school/division."""
    if _index_cache:
        return _index_cache
    for division, gender in UNIVERSE_PAIRS:
        try:
            div = load_division(division, gender)
        except FileNotFoundError:
            continue
        for prog in div.programs:
            for pr in _base_roster(prog):
                _index_cache[pr.pid] = pr
    return _index_cache


def player_by_pid(pid: str):
    """Look up a base Prospect by pid across all universes (editor support)."""
    return _global_index().get(pid)


def build_roster(p: Program):
    """Program roster with editor overrides applied. With no overrides this is
    exactly the deterministic `_base_roster`. Overrides can (a) move a player to
    any program in any division and (b) pin a team's lineup order — so the dual
    simulator, team pages and season sims all reflect your edits."""
    from app import overrides as ov
    base = _base_roster(p)
    moves = ov.get_moves()        # pid -> destination school (tiny table)
    lineups = ov.get_lineups()    # school -> ordered pids
    # PER-PROGRAM gate: this program is byte-identical to its base roster unless it
    # has a lineup pin, a player moving IN, or a player moving OUT. The old check
    # gated on the GLOBAL `ov.any_overrides()`, so the instant ONE lineup pin — or
    # one accumulated `prestige_dyn` row — existed, EVERY program in the world took
    # the heavy path below (get_index, deep-copy, re-sort, re-allocate), turning a
    # single-team edit into a whole-world rebuild that starves the worker. Gating
    # per program keeps the cost proportional to what actually changed. (Equivalent
    # because the heavy path's tail — sort by current_overall + allocate_scholarships
    # — is exactly what `_base_roster` already did.) See
    # docs/AAR-cache-invalidation-scope-lineup-stall.md.
    if (p.school not in lineups
            and p.school not in moves.values()
            and not any(pr.pid in moves for pr in base)):
        return base
    if p.key in _eff_cache:
        return _eff_cache[p.key]

    # Base players minus anyone moved away to a different school.
    roster = [pr for pr in base
              if moves.get(pr.pid, p.school) == p.school]
    # Players moved INTO this school from elsewhere (deep-copied so we never
    # mutate the cached base roster of their origin program).
    idx = _global_index()
    present = {pr.pid for pr in roster}
    pg = _pick_gender(p.gender)
    for pid, dest in moves.items():
        if dest == p.school and pid not in present and pid in idx:
            src = idx[pid]
            if getattr(src, "gender", pg) != pg:      # don't bleed across men's/women's
                continue
            roster.append(copy.deepcopy(src))
            present.add(pid)

    roster.sort(key=lambda pr: pr.current_overall(), reverse=True)
    order = lineups.get(p.school)
    if order:
        pos = {pid: i for i, pid in enumerate(order)}
        big = len(order) + len(roster)
        roster.sort(key=lambda pr: pos.get(pr.pid, big))   # stable; pinned to front
    from app import economy
    economy.allocate_scholarships(roster, p.division, p.gender,
                                  scholarship_slots=scholarships.slots(p))
    _eff_cache[p.key] = roster
    return roster


LINEUP_SIZE = 6          # legacy/default; real lineups are per-division (lineup_size)

# Per-division dual formats (owner rule 2027-07 — docs/AAR-division-dual-formats.md).
# Real-world college tennis runs 6+3 because of court counts and Title IX roster
# math; this game has neither constraint, so each division picks a shape that makes
# depth matter. D1 keeps the consolidated doubles point (its identity — doubles
# stacking stays limited); every other division scores doubles per line, the
# 9-point construction most real non-D1 divisions use, scaled up.
#   D1: 10 singles + 5 doubles (consolidated)  -> 11 points, clinch 6
#   D2: 8 singles + 3 doubles (per-line)       -> 11 points, clinch 6
#   D3: 8 singles + 3 doubles (per-line)       -> 11 points, clinch 6
#   D4: 10 singles + 3 doubles (per-line)      -> 13 points, clinch 7
DUAL_FORMATS = {
    "D1": DualFormat(n_singles=10, n_doubles=5, doubles_team_point=True),
    "D2": DualFormat(n_singles=8, n_doubles=3, doubles_team_point=False),
    "D3": DualFormat(n_singles=8, n_doubles=3, doubles_team_point=False),
    "D4": DualFormat(n_singles=10, n_doubles=3, doubles_team_point=False),
}


def dual_format(division: str) -> DualFormat:
    """The dual shape a division plays. Unknown/legacy divisions get the classic
    6+3 (also what the cups and standalone engine callers use)."""
    return DUAL_FORMATS.get(division, CLASSIC)


def lineup_size(division: str) -> int:
    """How many singles courts a division's dual fields — the lineup, the ladder
    depth, and the per-division roster floor all key off this."""
    return dual_format(division).n_singles


def squad_and_ladder(p: Program) -> tuple[Team, list]:
    """(engine Team, top-N ladder of Prospects — N per division's dual format).
    Team.singles[i] is exactly ladder[i], so a singles line's player identity (pid)
    is unambiguous.

    A short roster is NOT patched here. Synthesising a filler at squad-build time
    produced a player with a pid that exists in no roster, no pid index and no
    persisted world — so a championship link or stamped honor pointed at nobody. The
    floor belongs where rosters actually change (`world.refill_walkons`), so the
    lineup are real, persisted, indexed players."""
    ladder = sorted(build_roster(p), key=lambda pr: pr.current_overall(),
                    reverse=True)[:lineup_size(p.division)]
    return Team(name=p.school, singles=[pr.engine_player() for pr in ladder]), ladder


def build_squad(p: Program) -> Team:
    """Deterministic engine Team (top-6 ladder) for a program (cached)."""
    if p.key in _squad_cache:
        return _squad_cache[p.key]
    team = squad_and_ladder(p)[0]
    _squad_cache[p.key] = team
    return team
