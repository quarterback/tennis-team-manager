"""
Play to Clinch web app (Flask) — the only way users touch the sim, mirroring the
O27 baseball model (web UI over a sim engine).

Implemented now: the **Rankings / Power Index** flagship (design kit
ui_kits/rankings) + the Methodology page. Other nav sections are roadmap
placeholders (P2/P6/P7/P8) so the chrome is complete and navigable.

Run:  python3 manage.py runserver   (PORT env to override; default 5000)
"""
from __future__ import annotations

import logging
import os
import threading
from markupsafe import escape as _html_escape
from flask import (Flask, render_template, request, abort, redirect, url_for,
                   jsonify, make_response, Response, send_file)

from .rankings_data import all_schools, crest
from .sim import run_dual_view, FIDELITIES, programs_for
from .state import (ranking_rows, singles_ranking_rows, doubles_ranking_rows,
                    conferences_for, get_bracket, get_doubles_championship,
                    get_singles_championship, championship_years, get_world_cup,
                    past_individual_champions, UNIVERSES, FIELD_PRESETS,
                    recruit_rows, get_recruit, recruit_profile, team_roster,
                    player_career_table, player_career_records, search_players,
                    results_by_week, ncaa_bracket_view, ncaa_bracket_years,
                    ita_bracket_view, ita_bracket_years, transfer_portal_view,
                    RECRUIT_GENDERS, editor_roster, all_programs_grouped,
                    all_programs_by_universe, coach_move_tree,
                    active_overrides, reset_all, reset_lineup, teams_by_conference, coaching_staff,
                    junior_ranking_rows, junior_nation_boards, junior_leaders, junior_feed,
                    junior_tournaments, junior_tournament_detail,
                    recruiting_hub, signing_tracker, team_recruiting_class,
                    junior_setup_view, save_junior_setup, reset_junior_setup,
                    dashboard_view, data_portal_view, team_budget, team_results,
                    program_history,
                    conference_schools, team_conference, conference_ratings,
                    world_hub, player_career, get_coach, injury_rows, fall_portal_view,
                    player_ranks, player_journey)
from .state import preseason_view as preseason_view_data
from .state import jhsaa_front_view, jhsaa_paper_view
from .state import jhsaa_reclass_view, jhsaa_realignments_view, jhsaa_portal_view
from .state import (jhsaa_view, jhsaa_scope_view, jhsaa_school_view, jhsaa_past_winners,
                    jhsaa_bracket_view, jhsaa_toc_view, jhsaa_district_view, jhsaa_districts_view,
                    jhsaa_honors_view,
                    jhsaa_rankings_view, jhsaa_player_view, jhsaa_players_search,
                    jhsaa_computer_ratings_view, jhsaa_committee_view, jhsaa_coefficient_view,
                    jhsaa_misapplied_players, jhsaa_lineup_lab, jhsaa_schools_view,
                    jhsaa_titles_view, jhsaa_individual_view, jhsaa_realism_view,
                    jhsaa_flights_view,
                    jhsaa_jv_state_view,
                    jhsaa_district_jv_view,
                    jhsaa_individual_winners, jhsaa_retired_view,
                    jhsaa_repeat_poy, jhsaa_repeat_individual_champions,
                    jhsaa_alumni_view,
                    jhsaa_career_wins_view, jhsaa_program_wins_view, jhsaa_dual_view)
from .state import (preseason_portal_view, recruit_economy_view, portal_class_rankings,
                    wire_view)
from .state import my_program_view, my_schedule_plan, my_season_report, job_offers
from .state import staff_search
from app import world as wd
from app.juniors import US_STATES
from .pagination import paginate
from .awards import (season_awards, player_career_honors, stamp_world_honors,
                     coach_career_honors, coach_honor_records,
                     coach_career_table, coach_player_awards,
                     awards_archive, archive_years)

from app import seasonmode as sm
from app import gtt_seasonmode as gs
from app import overrides as ov
from app.ncaa import load_division
from .state import DEFAULT_SEED

# The coached program (career mode) is per-save state, resolved at request time
# from worldconfig.user_program() — NOT a module constant. None => spectator mode
# (the "Your team" nav group hides entirely). See docs/DESIGN-team-takeover-career-mode.md.

# A cold prime (fresh machine, or a rebuild after a week advance / roster move)
# materialises the whole world's rosters and can take a minute+. Rather than block
# the request — and the GIL, which would starve /api/health and trip fly's recycle
# loop — we warm in a background thread and answer instantly with this loader, which
# polls /api/ready and reloads itself once the world is warm. Self-contained (no
# base.html / context processor, which would themselves touch the cold world).
# ---- Waiting pictures -------------------------------------------------------
# The owner's pictures, shown full-window wherever the game makes the player
# wait: the cold-start loader below and base.html's loading overlay (a week
# advance, a world build). Every picture file in static/photos is used, so
# adding one to the folder is the whole job. Listing a folder touches no
# world, which the loader depends on (see the note above it). Empty folder →
# both screens keep their plain dark look.
_PHOTOS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "photos")
_photo_list: dict = {"v": None}


def _photo_names() -> list[str]:
    names = _photo_list["v"]
    if names is None:
        try:
            names = sorted(f for f in os.listdir(_PHOTOS_DIR)
                           if f.lower().endswith((".webp", ".jpg", ".jpeg", ".png")))
        except OSError:
            names = []
        _photo_list["v"] = names
    return names


def _about() -> dict:
    """Credits and version. `about.json` at the repo root is the one place the
    credits live (the desktop build reads the same file for the Mac About panel
    and the Windows file details). A built copy also carries build-info.json;
    a copy run from source has no version to show."""
    import json
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        with open(os.path.join(root, "about.json"), encoding="utf-8") as fp:
            out = json.load(fp)
    except (OSError, ValueError):
        out = {"name": "Play to Clinch", "credits": []}
    try:
        with open(os.path.join(root, "build-info.json"), encoding="utf-8") as fp:
            out["build_info"] = json.load(fp)
    except (OSError, ValueError):
        out["build_info"] = None
    return out


def _loading_html() -> str:
    """The cold-start loader with the picture list filled in."""
    import json
    return LOADING_HTML.replace("__PHOTOS__", json.dumps(_photo_names()))


_warming = threading.Event()        # set while a background warm is in flight
_warmed_salt = {"v": None}          # generation salt whose first (slow) prime is done
LOADING_HTML = """<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Play to Clinch — loading…</title>
<style>
 html,body{height:100%;margin:0}
 body{display:flex;align-items:center;justify-content:center;flex-direction:column;gap:22px;
   font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
   background:#0f1720;color:#e8edf2}
 .ring{width:46px;height:46px;border:4px solid #25323f;border-top-color:#2bb3c0;
   border-radius:50%;animation:spin 1s linear infinite}
 @keyframes spin{to{transform:rotate(360deg)}}
 .t{font-size:15px;font-weight:600;letter-spacing:.02em}
 .s{font-size:12.5px;color:#8a99a8;max-width:300px;text-align:center;line-height:1.5}
 /* With pictures: one fills the window and the message moves to its foot. */
 .pic{position:fixed;inset:0;background:center/cover no-repeat;opacity:0;transition:opacity .9s ease}
 .pic.on{opacity:1}
 .shade{display:none}
 .msg{display:contents}
 body.art{align-items:flex-start;justify-content:flex-end;gap:0}
 /* The message sits in a dark glass box so it reads over any picture. */
 body.art .msg{display:block;position:relative;margin:0 clamp(16px,4vw,48px) clamp(20px,6vh,48px);
   padding:22px 26px;max-width:600px;border-radius:12px;background:rgba(9,14,12,.80);
   -webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px);border:1px solid rgba(255,255,255,.14)}
 body.art .ring{width:22px;height:22px;border-width:3px;border-color:rgba(255,255,255,.3);
   border-top-color:#fff;display:inline-block;vertical-align:middle;margin-right:12px}
 body.art .t{display:inline-block;vertical-align:middle;font-size:clamp(26px,4vw,44px);font-weight:700;letter-spacing:0}
 body.art .s{font-size:16px;color:#d6dde5;max-width:560px;text-align:left;margin-top:12px}
 @media (prefers-reduced-motion:reduce){.pic{transition:none}}
</style></head><body>
 <div class=pic id=pa></div><div class=pic id=pb></div><div class=shade></div>
 <div class=msg>
 <div class=ring></div>
 <div class=t>Warming up the league…</div>
 <div class=s>Building this season's rosters and ratings. This can take up to a minute on a cold start, and the page loads by itself when it's ready.</div>
 </div>
 <script>
 (function(){
   var art=__PHOTOS__.sort(function(){return Math.random()-0.5});
   if(!art.length) return;
   document.body.className='art';
   var L=[document.getElementById('pa'),document.getElementById('pb')],at=0,front=0;
   function next(){
     var u='/static/photos/'+art[at++%art.length],img=new Image();
     img.onload=function(){front=1-front;L[front].style.backgroundImage='url("'+u+'")';
       L[front].className='pic on';L[1-front].className='pic';};
     img.src=u;
   }
   next(); setInterval(next,7000);
 })();
 (function poll(){
   fetch('/api/ready',{cache:'no-store'}).then(function(r){return r.json()})
     .then(function(d){ if(d&&d.ready){ location.reload(); } else { setTimeout(poll,1500); } })
     .catch(function(){ setTimeout(poll,2500); });
 })();
 </script>
</body></html>"""

# A JHSAA-only save (`world.get_or_create_jhsaa_only`, `skip_college=True`) holds
# no college rosters at all, so `is_primed()`'s `bool(_roster_cache)` term can
# never go true — `prime()` succeeds and fills nothing. Opened through the
# ORDINARY college launch, every route therefore fell to the cold-start loader
# above and polled /api/ready every 1.5s forever: no page ever rendered, and a
# spinner is indistinguishable from a slow warm, so it reads as "the sim is
# hanging" rather than "you opened the wrong database". The universe is fine —
# it is the launch that is wrong. Say precisely that and name the launcher.
# Doctrine (CLAUDE.md, ONE WORLD PER SAVE): never degrade onto a second
# universe, and never let a should-be-crash render as plausible waiting.
JHSAA_ONLY_HTML = """<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Play to Clinch — wrong database</title>
<style>
 html,body{height:100%;margin:0}
 body{display:flex;align-items:center;justify-content:center;
   font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
   background:#0f1720;color:#e8edf2;padding:24px}
 .w{max-width:620px}
 h1{font-size:19px;margin:0 0 14px;letter-spacing:.01em}
 p{font-size:14px;line-height:1.62;color:#b9c6d2;margin:0 0 14px}
 code{background:#1a2430;border:1px solid #26333f;border-radius:5px;
   padding:2px 7px;font-size:13px;color:#8fd6de;word-break:break-all}
 pre{background:#1a2430;border:1px solid #26333f;border-radius:7px;
   padding:13px 15px;font-size:13px;color:#8fd6de;overflow-x:auto;margin:0 0 14px}
 .n{font-size:12.5px;color:#7d8b99;line-height:1.6}
</style></head><body><div class=w>
 <h1>This is a JHSAA-only save, opened through the college launch.</h1>
 <p>The database at <code>__PATH__</code> holds a high-school universe and no
 college rosters, so the league can never finish warming up — which is why every
 page sat on the loading spinner.</p>
 <p><strong>Nothing is lost and nothing was changed.</strong> Start it with the
 lab launcher instead, which binds the canonical database and sets
 <code>JHSAA_LAB_MODE</code>:</p>
 <pre>scripts/jhsaa_lab_server.sh</pre>
 <p class=n>Then open <code>http://localhost:5050/jhsaa</code>. If you expected a
 college save here, the path above is not the one you meant — check the
 <code>save:</code> line printed at boot before looking for drift or corruption.</p>
</div></body></html>"""

# THE MENU BAR (owner brief 2027-01, docs/information-architecture.md). The game
# only ships as a desktop program, and its window has no address bar and no
# browser buttons, so these menus plus Back and Forward are the ONLY way to
# move. One row of named menus that drop down, the same on every page: the
# model the owner approved for Viperball (Tony La Russa Baseball), not a
# website bar. A page is only reachable if it is in a menu or linked from a
# page that is, so every screen with no parent record sits here. "My team" is
# resolved per request against the coached program and is left out when the
# save has none. `{"sep": True}` draws a rule between groups of one menu.
_SEP = {"sep": True}


def _mi(id, label, endpoint, **args):
    return {"id": id, "label": label, "endpoint": endpoint, "args": args}


NAV_GROUPS = [
    ("Game", [
        _mi("title", "Title screen", "title"),
        _mi("newgame", "New game", "onboarding"),
        _mi("savecopy", "Save a copy", "export_db"),
        _SEP,
        _mi("world", "Divisions and settings", "world_view"),
        _mi("guide", "Guide", "guide"),
        _mi("methodology", "Methodology", "methodology"),
        _mi("credits", "Credits", "credits"),
    ]),
    ("My team", [
        _mi("my_program", "Clubhouse", "my_program"),
        _mi("roster", "Roster", "teams"),
        _mi("schedule", "Schedule", "season_schedule"),
        _mi("my_schedule", "Plan schedule", "my_schedule"),
        _mi("preseason", "Preseason", "preseason_view"),
        _SEP,
        _mi("intel_targets", "Transfer targets", "intel_my_targets"),
        _mi("my_report", "Season report", "my_report"),
        _mi("my_offers", "Job offers", "my_offers"),
    ]),
    ("Season", [
        _mi("season", "Overview", "season_hub"),
        _mi("dashboard", "Dashboard", "dashboard"),
        _mi("results", "Results", "results"),
        _mi("season_schedule", "Schedule", "season_schedule"),
        _mi("standings", "Standings", "season_standings"),
        _mi("rankings", "Rankings", "rankings"),
        _mi("polls", "Polls", "polls_page"),
        _mi("teams", "All teams", "teams"),
        _mi("injuries", "Injuries", "injuries_page"),
        _SEP,
        _mi("ita", "Preseason NIT", "season_ita"),
        _mi("ncaa", "NCAA bracket", "ncaa_bracket"),
        _mi("projection", "Bracket projection", "projection"),
        _mi("singles", "Singles championship", "singles_championship"),
        _mi("doubles", "Doubles championship", "doubles_championship"),
        _mi("worldcups", "World Cups", "world_cups"),
        _SEP,
        _mi("awards", "Awards", "awards"),
        _mi("hof", "Hall of Fame", "hall_of_fame"),
    ]),
    ("Recruiting", [
        _mi("desk", "Desk", "desk"),
        _mi("rec_hub", "Recruiting hub", "recruiting_hub_page"),
        _mi("recruiting", "Recruiting board", "recruiting"),
        _mi("signings", "Signing tracker", "signing_tracker_page"),
        _mi("rec_econ", "Scholarship economy", "recruit_economy_page"),
        _mi("wire", "The Wire", "wire_page"),
        _SEP,
        _mi("transfers", "Transfer portal", "transfers"),
        _mi("portal_rk", "Portal rankings", "portal_rankings_page"),
        _mi("intel_search", "Portal search", "intel_portal_search"),
        _mi("fall_portal", "Fall portal", "fall_portal"),
        _mi("ps_portal", "Preseason portal", "preseason_portal"),
        _SEP,
        _mi("staff", "Staff search", "staff_search_page"),
    ]),
    # ‼️ JUNIOR TENNIS IS ITS OWN SECTION (owner rule 2026-08). The high-school
    # association, the junior rankings and the junior tour are about players who
    # have not signed anywhere yet; they were once scattered through managing a
    # college roster and could not be found.
    ("Juniors", [
        _mi("jhsaa", "High school", "jhsaa_front"),
        _mi("jh_transfers", "High school transfers", "jhsaa_transfers"),
        _SEP,
        _mi("juniors", "Junior rankings", "junior_rankings"),
        _mi("jrtour", "Junior tour", "junior_tour"),
        _mi("junior_setup", "Junior tour setup", "junior_setup"),
    ]),
    ("Analytics", [
        _mi("intel", "Overview", "intel_hub"),
        _mi("intel_teams", "Team scanner", "intel_teams"),
        _mi("intel_arch", "Lineup Architect", "intel_architect"),
        _mi("intel_lineups", "Lineup Lab", "intel_lineups"),
        _mi("intel_under", "Underplaced talent", "intel_underplaced"),
        _mi("intel_aid", "Playing time", "intel_scholarships"),
        _mi("data", "Data portal", "data_portal"),
    ]),
    ("Pro tour", [
        _mi("gtt", "Overview", "gtt_hub"),
        _mi("gtt_sched", "Schedule", "gtt_schedule"),
        _mi("gtt_lead", "Leaders", "gtt_leaders"),
        _mi("gtt_draft", "Draft", "gtt_draft"),
        _mi("gtt_alumni", "Alumni", "gtt_alumni"),
        _mi("gtt_hall", "Hall of Fame", "gtt_hall"),
    ]),
    ("Tools", [
        _mi("search", "Search", "search"),
        _mi("editor", "Editor", "editor"),
        _SEP,
        _mi("dual", "Dual match", "dual"),
        _mi("bracket", "Custom bracket", "bracket"),
        _SEP,
        _mi("clinch", "Clinch Report", "clinch_home"),
        # The report is a static site rendered ONCE; nothing else links back to
        # the build form after the first build, so it silently froze at that
        # season (owner, 2026-09). This is the way to it.
        _mi("clinch_manage", "Rebuild report", "clinch_manage"),
        _mi("research_export", "Export research data", "research_export"),
    ]),
]

# The high school game (desktop "lab" mode) has its own two menus. Its season
# pages carry the association's own section rail below the bar.
LAB_NAV_GROUPS = [
    ("High school", [
        _mi("jhsaa_lab", "Seasons", "jhsaa_lab"),
        _mi("jhsaa", "Results", "jhsaa_front"),
        _mi("jh_schools", "Schools", "jhsaa_schools"),
        _mi("jh_players", "Players", "jhsaa_players"),
    ]),
    ("Tools", [
        _mi("guide", "Guide", "guide"),
        _mi("clinch", "Clinch Report", "clinch_home"),
        _mi("clinch_manage", "Rebuild report", "clinch_manage"),
        _mi("research_export", "Export results", "research_export"),
    ]),
]

# Before a game exists there is nothing for the other menus to open.
NO_GAME_NAV_GROUPS = [
    ("Game", [
        _mi("title", "Title screen", "title"),
        _mi("newgame", "New game", "onboarding"),
        _mi("guide", "Guide", "guide"),
        _mi("credits", "Credits", "credits"),
    ]),
]

def _active_nav(req) -> str:
    p = req.path
    if p == "/":                          return "dashboard"
    if p.startswith("/title"):            return "title"
    if p.startswith("/credits"):          return "credits"
    if p.startswith("/start"):            return "newgame"
    if p.startswith("/my-program/offers"):   return "my_offers"
    if p.startswith("/my-program/report"):   return "my_report"
    if p.startswith("/my-program/schedule"): return "my_schedule"
    if p.startswith("/my-program"):       return "my_program"
    if p.startswith("/preseason-portal"): return "ps_portal"
    if p.startswith("/fall-portal"):      return "fall_portal"
    if p.startswith("/polls"):            return "polls"
    if p.startswith("/world-cups"):       return "worldcups"
    if p.startswith("/search"):           return "search"
    if p.startswith("/preseason"):        return "preseason"
    if p.startswith("/world"):            return "world"
    if p.startswith("/data"):             return "data"
    if p.startswith("/research/export"):  return "research_export"
    if p.startswith("/clinch/manage"):    return "clinch_manage"
    if p.startswith("/clinch"):           return "clinch"
    if p.startswith("/rankings"):         return "rankings"
    if p.startswith("/results"):          return "results"
    if p.startswith("/injuries"):         return "injuries"
    if p.startswith("/ncaa"):             return "ncaa"
    if p.startswith("/awards"):           return "awards"
    if p.startswith("/hall-of-fame"):     return "hof"
    if p.startswith("/season/standings"): return "standings"
    if p.startswith("/season/schedule"):
        # The coached team's schedule is a My team page; any other is the season's.
        from app import worldconfig
        prog = worldconfig.user_program()
        return "schedule" if prog and req.args.get("school") == prog["school"] else "season_schedule"
    if p.startswith("/season/ita"):       return "ita"
    if p.startswith("/season"):           return "season"
    if p.startswith("/dual"):             return "dual"
    if p.startswith("/projection"):       return "projection"
    if p.startswith("/singles-championship"): return "singles"
    if p.startswith("/doubles-championship"): return "doubles"
    if p.startswith("/bracket"):          return "bracket"
    if p.startswith("/tools/junior"):     return "junior_setup"
    # The programs editor and the transfer board are both checked BEFORE the
    # section, since they're prefix matches on /jhsaa and would otherwise light
    # the High School entry instead of their own nav item.
    if p.startswith("/jhsaa/transfers"):  return "jh_transfers"
    if os.environ.get("JHSAA_LAB_MODE"):
        if p.startswith("/jhsaa/school"):  return "jh_schools"
        if p.startswith("/jhsaa/player"):  return "jh_players"
    if p == "/desk":                      return "desk"
    if p.startswith("/jhsaa-lab"):        return "jhsaa_lab"
    if p.startswith("/jhsaa"):            return "jhsaa"
    if p.startswith("/juniors/tour") or p.startswith("/juniors/tournament"): return "jrtour"
    if p.startswith("/intel/lineups"):    return "intel_lineups"
    if p.startswith("/intel/teams"):      return "intel_teams"
    if p.startswith("/intel/architect"):  return "intel_arch"
    if p.startswith("/intel/underplaced"): return "intel_under"
    if p.startswith("/intel/scholarships"): return "intel_aid"
    if p.startswith("/intel/my-targets"): return "intel_targets"
    if p.startswith("/intel/portal-search"): return "intel_search"
    if p.startswith("/intel"):            return "intel"
    if p.startswith("/staff-search"):     return "staff"
    if p.startswith("/recruiting/team"):  return "signings"
    if p.startswith("/recruiting/signings"): return "signings"
    if p.startswith("/portal-rankings"):  return "portal_rk"
    if p.startswith("/wire"):             return "wire"
    if p.startswith("/transfers"):        return "transfers"
    if p.startswith("/recruiting/hub"):   return "rec_hub"
    if p.startswith("/juniors"):          return "juniors"
    if p.startswith("/recruit"):          return "recruiting"
    if p.startswith("/teams") or p.startswith("/player"):
        from app import worldconfig
        prog = worldconfig.user_program()
        return "roster" if prog and req.args.get("school") == prog["school"] else "teams"
    if p.startswith("/editor"):           return "editor"
    if p.startswith("/gtt/hall-of-fame"): return "gtt_hall"
    if p.startswith("/gtt/alumni"):       return "gtt_alumni"
    if p.startswith("/gtt/schedule"):     return "gtt_sched"
    if p.startswith("/gtt/leaders"):      return "gtt_lead"
    if p.startswith("/gtt/draft"):        return "gtt_draft"
    if p.startswith("/gtt"):              return "gtt"
    if p.startswith("/methodology"):      return "methodology"
    if p.startswith("/guide"):            return "guide"
    return ""


def _game_context():
    """Persistent world state for the top bar (year / week / signed class).
    None before a world is started, so the bar hides cleanly."""
    try:
        if not wd.exists():
            return None
        w = wd.load_world()
        # Reflect the live stage across ACTIVE universes (cheap single-row reads),
        # so the bar reads "Conf tournaments" / "NCAA championship" instead of
        # always "Regular season".
        import app.seasonmode as sm
        from app import worldconfig
        _ORD = {"ita_kickoff": 0, "ita_indoor": 1, "fall_portal": 1.5, "regular": 2,
                "conf_tournaments": 3, "selection": 4, "ncaa": 5, "complete": 6}
        _LBL = {"ita_kickoff": "NIT Kickoff Weekend", "ita_indoor": "Preseason NIT",
                "fall_portal": "Fall transfer portal", "regular": "Regular season",
                "conf_tournaments": "Conference tournaments", "selection": "Bracket reveal",
                "ncaa": "NCAA championship", "complete": "Postseason complete"}
        phases = []
        for _v, d, g, _lbl in UNIVERSES:
            if not worldconfig.is_active(d, g):
                continue
            # READ, never create: the shell renders on every page, and
            # get_or_create here built a whole college season on the request
            # thread the first time a page opened on a save that had none (every
            # JHSAA lab page, every year). A missing season just isn't counted.
            _sid = sm.find_season(d, g, seed=wd.current_year_seed())
            s = sm.load_season(_sid) if _sid else None
            if s:
                phases.append(s.get("phase", "regular"))
        stage = min(phases, key=lambda p: _ORD.get(p, 0)) if phases else "regular"
        # The header's advance button is now the ONLY advance control in the app
        # (the Season Hub's per-universe one desynced saves — see
        # docs/AAR-universe-desync-season-hub-advance.md), so its label has to carry
        # what that page's button used to say about the stage.
        _ACT = {"ita_kickoff": "Run NIT Kickoff", "ita_indoor": "Run NIT Indoor",
                "fall_portal": "Review fall portal", "regular": "Advance week",
                "conf_tournaments": "Run conference tournaments", "selection": "Start NCAA championship",
                "ncaa": "Advance NCAA round", "complete": "Finalize season"}
        action = _ACT.get(stage, "Advance week")
        # The offseason runs as separate steps; the button names the one that's next.
        # AWARDS COME FIRST: /world/advance deliberately refuses to advance while any
        # active universe's honors are unstamped, so advertising the cup here made the
        # button a no-op — it redirected and nothing happened, and the real next step
        # was only reachable from the World Hub. Name (and post to) the awards step
        # until it's done. Only computed in the offseason, so it costs nothing in-season.
        awards_pending = False
        _hs_sim = worldconfig.jhsaa_sim()
        if stage == "complete":
            import app.honors as honors
            awards_pending = not all(honors.has_season(wd.display_base_year() + w["year"], d, g)
                                     for (d, g) in wd._active_unis())
            if awards_pending:
                action = "Run awards"
            elif not wd.cups_done(w):
                action = "Run Davis / BJK Cup"
        # The three JHSAA labels exist only for a save that simulates the
        # association (`worldconfig.jhsaa_sim`, owner rule 2026-11) — the same
        # condition `advance_week` runs those steps under, or the button would
        # advertise a step the click does not take.
        elif _hs_sim and w["week"] == 0 and w["year"] > 0 and not wd.jhsaa_done(w) and _reclass_open(w):
            # A reclassification proposal is open: the advance holds on it, so the
            # button sends the reader to the review page (the fall-portal shape).
            stage, action = "jhsaa_reclass", "Review reclassification"
        elif _hs_sim and w["week"] == 0 and not wd.jhsaa_done(w) and _portal_open(w):
            # The rising-freshman portal (rule 2100) holds the same way.
            stage, action = "jhsaa_portal", "Review rising-freshman portal"
        elif _hs_sim and w["week"] == 0 and not wd.jhsaa_done(w):
            # The JHSAA rung runs FIRST at week 0 (before the pros, before any college
            # dual — see advance_week), so the button must advertise it first or it
            # reads "Run NIT Kickoff" / "Run pro offseason" and then visibly does
            # neither, costing an unexplained extra click.
            action = "Play JHSAA season"
        elif w["week"] == 0 and w["year"] > 0 and not wd.pros_rolled(w):
            action = "Run pro offseason"
        # ‼️ TWO CALENDARS, ONE CLOCK (owner report 2026-09). The JHSAA season is
        # a year AHEAD of the college one by design — its year runs summer→spring
        # and its seniors are the class the college season then recruits
        # (`world.jhsaa_season_year` = BASE + index + 1). The masthead chip used
        # to show the college year on every page, so on a JHSAA surface the
        # corner said 2072 under a page full of 2073 — "the one in the corner is
        # wrong". The shell shows `jh_year` while the reader is in the High
        # School section, so the corner always agrees with the page under it.
        return {"year": wd.display_base_year() + w["year"], "jh_year": wd.display_base_year() + w["year"] + 1,
                "season_no": w["year"] + 1,
                "week": w["week"], "phase": _LBL.get(stage, "Regular season"),
                "stage": stage, "action": action, "awards_pending": awards_pending,
                "complete": stage == "complete",
                "signed": sum(wd.signed_counts().values())}
    except Exception:
        return None


def _portal_open(w: dict) -> bool:
    """Whether a rising-freshman portal proposal is open (or due and about to be)
    — one indexed row, like `_reclass_open`. Never OPENS one: building the slate
    projects ~180 ladders, and the shell renders on every page."""
    try:
        from app import jhsaa_portal as jp
        return jp.pending(w["id"]) is not None or jp.due(w)
    except Exception:
        return False


def _reclass_open(w: dict) -> bool:
    """Whether a JHSAA reclassification proposal is open (or due and about to be):
    resolved once per shell render, cheap — one indexed row."""
    try:
        from app import jhsaa_reclass as rc
        return rc.pending(w["id"]) is not None or rc.due(w)
    except Exception:
        return False


def _universe(req) -> tuple[str, str, str, str]:
    """Resolve (division, gender, label, u-key) from the request. POST forms carry
    `u` as a hidden field (no query string), so fall back to the form body — without
    it an editor edit for any non-default universe is validated against the D1-men
    roster. `request.form` is empty on GET, so this is a no-op there."""
    u = req.args.get("u") or req.form.get("u") or "D1-men"
    match = next((x for x in UNIVERSES if x[0] == u), UNIVERSES[0])
    _, division, gender, label = match
    return division, gender, label, match[0]


def _str_scale_rows():
    """STR ↔ UTR ↔ WTN reference rows, derived from the canonical band in
    app.str_rating so the table can never drift from the engine. STR is the
    game-native 31–57 scale; UTR is the upward-facing real-world comparison
    (1.00–16.50); WTN is the inverse-facing one (40 beginner → 1 elite). The
    UTR/WTN endpoints line up cleanly with the band, but they're separate
    proprietary systems, so treat the off-anchor values as approximate."""
    from app.str_rating import STR_MIN, STR_MAX
    span = STR_MAX - STR_MIN                      # 26.0
    rows = []
    for s in range(int(STR_MIN), int(STR_MAX) + 1):
        utr = 1.0 + (s - STR_MIN) / span * 15.5   # 1.00 → 16.50
        wtn = 40.0 - (s - STR_MIN) / span * 39.0   # 40 → 1
        rows.append({"str": s, "utr": round(utr, 2), "wtn": round(wtn, 1)})
    return rows


# ---- Colour schemes -----------------------------------------------------------
# The picker's list. Keys match the `[data-theme="…"]` blocks in
# `static/css/tokens/colors.css`, and the default is the bare `:root` — so
# "Ensign" carries no attribute at all. Ported from the Varsity Apex sheet along
# with the palettes themselves; ten light schemes, no dark mode.
SCHEMES = [
    ("default",    "Clinch",     "Midnight violet · dust grey · carrot · emerald · flag red"),
    ("ensign",     "Ensign",     "Deep twilight · cobalt · white · red · oxblood"),
    ("laurel",     "Laurel",     "Evergreen · crimson · parchment · pink · amber"),
    ("apex",       "Apex",       "Prussian · amber · snow · flag red · steel blue"),
    ("rally",      "Rally",      "Blue bell · aqua · lemon · tiger flame · racing red"),
    ("clay",       "Clay",       "Neon pink · coral · petal · sand · olive"),
    ("floodlight", "Floodlight", "Shadow · indigo · canary · mint · cherry"),
    ("ember",      "Ember",      "Bordeaux · iron · peach · caramel · teal"),
    ("harbor",     "Harbor",     "Ink · ocean · jungle teal · peach · red"),
    ("citrus",     "Citrus",     "Electric aqua · pearl aqua · beige · pumpkin · harvest"),
    ("pitch",      "Pitch",      "Mint · olive · sea green · amber · black"),
]

# Serializes `/world/advance` (and its standalone-season fallback) across
# gthreads. Stepping the world (or a standalone season, in seasonmode) can hold
# a single open SQLite write transaction across MANY duals (every active
# universe's whole week, sometimes a full postseason round) — easily longer
# than the 5s busy timeout. A second overlapping POST (a double-click, a slow
# first request plus a retry, two tabs) used to open its own writer against the
# same file mid-transaction and die with sqlite3.OperationalError: database is
# locked deep in the per-dual write. One button, one clock — so a duplicate
# advance while one is already running is a no-op, not a second writer. Mirrors
# `world._prime_lock`'s reason for existing.
_advance_lock = threading.Lock()


def create_app(boot_warm: bool = True) -> Flask:
    """`boot_warm=False` skips the background cache warm. `main()` passes it for
    the debug reloader's PARENT process, which only watches files and never
    serves a request: warming there spent the same minutes of CPU twice."""
    app = Flask(__name__)

    # Create every DB schema up front (before any sim transaction) so nested
    # connections never deadlock on first-time table creation.
    from app import db as _db
    _db.bootstrap()

    # ‼️ SAY WHICH UNIVERSE THIS IS, at every boot (owner incident 2026-09).
    # A JHSAA lab world lives in its OWN database, bound by the lab launcher
    # (`scripts/jhsaa_lab_server.sh` → TENNIS_DB_PATH + JHSAA_LAB_MODE); a
    # plain launch reads ./tennis.db and will happily CREATE a fresh league
    # there. The two launches look identical until a page renders the wrong
    # year — the owner, who designed the split, lost an evening to it ("my
    # 2073 save says 2027"). One line at boot naming the file, the mode and
    # the world it holds is the difference between a two-second catch and a
    # forked-universe hunt. WARNING level on purpose: it must print under the
    # default logging config, like dbpath's fallback warning does.
    from app.dbpath import resolve_db_path as _rdp
    from app import world as _wd
    _w = _wd.load_world(_wd.DEFAULT_SEED)
    _mode = " [JHSAA LAB]" if os.environ.get("JHSAA_LAB_MODE") else ""
    # ‼️ A JHSAA SEASON IS NOT THE COLLEGE YEAR — this line printed `2026 + year`
    # for both, so a lab save at world year 49 announced "season 2075" while its
    # archive, its pages and its research export all said 2076
    # (`jhsaa_season_year` is BASE_YEAR + year + 1, because the season's seniors
    # ARE that recruiting class). One off-by-one, and it landed on the ONE line
    # this repo tells you to read FIRST when a save looks wrong — so the
    # diagnostic for "am I in the right universe?" was itself evidence of a
    # discrepancy that does not exist. A JHSAA-only world has no college season
    # to name at all; ask which kind of world this is (one indexed probe, boot
    # only) and name the season that world actually plays.
    _season = ""
    if _w:
        # `display_year`: a backdated lab save (a canonical-history reset, or one
        # awaiting `attach_college`) must have its boot line agree with its pages —
        # this is the line the repo says to read FIRST when a save looks wrong,
        # and an identity year here beside displayed years everywhere else IS the
        # forked-universe scare it exists to prevent. Offset 0 is the identity.
        _season = (f"JHSAA season {_wd.display_year(_wd.jhsaa_season_year(_w))}"
                   if _wd.is_jhsaa_only(_wd.DEFAULT_SEED)
                   else f"season {_wd.display_base_year() + _w['year']}")
    logging.getLogger("baseline.server").warning(
        "save%s: %s — %s", _mode, _rdp(),
        f"world year {_w['year']} ({_season})" if _w else
        "NO WORLD YET — a new league will be created on first load. If you "
        "expected an existing save (or a JHSAA lab world, which lives in its "
        "own database via scripts/jhsaa_lab_server.sh), stop and check the "
        "path above.")
    # ‼️ AND NAME THE UNIVERSE YOU ARE *NOT* OPENING. The canonical-path guard in
    # `dbpath` only fires under JHSAA_LAB_MODE, so it is inert on exactly the
    # launch that loses a save: a plain start reads ./tennis.db while the real
    # JHSAA universe sits untouched in the lab's own file, and both launches look
    # identical until a page renders the wrong year. Advisory, never fatal — a
    # plain launch IS the ordinary college game, so this must not refuse it; it
    # just makes the fork impossible to miss at the one moment it is cheap to
    # catch. Loudest when this file has no world at all, since that is the launch
    # that CREATES a second universe rather than merely reading one.
    if not os.environ.get("JHSAA_LAB_MODE"):
        try:
            from app.dbpath import JHSAA_LAB_CANONICAL_DB
            from app.jhsaa_lab_startup import canonical_universe_elsewhere
            other = canonical_universe_elsewhere(JHSAA_LAB_CANONICAL_DB, _rdp())
        except Exception:                 # advisory only — never break a boot
            other = None
        if other:
            logging.getLogger("baseline.server").warning(
                "%s a JHSAA lab universe exists at %s. This process is NOT "
                "using it; open it with scripts/jhsaa_lab_server.sh.",
                "‼️ ABOUT TO CREATE A NEW LEAGUE —" if not _w
                else "NOTE:", other)

    # Warm the expensive caches at BOOT, off the request path, in a daemon thread.
    # The first reload after a cold start or a Fly machine recycle otherwise pays
    # (and BLOCKS the single gunicorn worker on) the ~170MB roster build plus the
    # junior-circuit recruit build — which holds the GIL, starves /api/health, and
    # gets the machine recycled mid-build: the crash-on-reload loop. Doing it here
    # spends that cost once during the health-check grace window instead. The
    # roster prime is GIL-bound but runs with no user traffic yet; the recruit
    # prime offloads to a process pool, so it never holds the worker's GIL. Skipped
    # under pytest and via PTC_NO_BOOT_WARM; best-effort, since the lazy
    # request-path builds still cover anything this misses.
    # See docs/AAR-boot-cache-warm.md.
    import sys as _sys
    if boot_warm and "pytest" not in _sys.modules and not os.environ.get("PTC_NO_BOOT_WARM"):
        def _warm_caches_async():
            # ‼️ A JHSAA-ONLY SAVE HAS NO COLLEGE GAME TO WARM (owner report
            # 2026-11, "why is the high school game so slow"). The college steps
            # below built the national recruit boards in SPAWNED worker processes
            # (each re-importing the app and re-running the lab preflight on the
            # whole database) and created/loaded college seasons, all for pages a
            # lab never opens, while the warm thread held the GIL the high-school
            # pages were waiting on. A lazy college page still builds on demand.
            try:
                _college = not wd.is_jhsaa_only()
            except Exception:
                _college = True
            if _college:
                try:
                    wd.warm_caches()          # roster cache + every gender's recruit board
                except Exception:
                    pass                      # lazy paths still build on demand
                try:
                    from app.web import state as _state
                    _state.warm_championships()   # complete-season singles/doubles draws
                except Exception:
                    pass                      # per-key build lock + lazy path cover the rest
            try:
                # The JHSAA scouting census (Players / Mismatches / Lineup Lab
                # all read it) — ~10-20s a gender on the request thread if the
                # first Search pays it. Warmed here like the college prime, so
                # the boards' find=1 clicks land on a cache hit.
                # ‼️ Only for a world that EXISTS: the census used to resolve
                # via get_or_create, so on a fresh install this thread would
                # CREATE a league mid-onboarding (the one-world rule — never a
                # graceful fallback on world resolution).
                # ‼️ AND ONLY FOR A SAVE WITH A JHSAA SEASON TO SCOUT (owner rule
                # 2026-11). The college game no longer simulates the association,
                # so on an ordinary college save this was a whole-association
                # roster build per gender at every boot for pages nobody opens.
                from app.web import state as _state
                if wd.exists(DEFAULT_SEED):
                    _w = wd.load_world(DEFAULT_SEED)
                    for _g in ("boys", "girls"):
                        if wd.jhsaa_latest_season_year(_w["id"], _g):
                            _state._jhsaa_all_players(DEFAULT_SEED, _g)
            except Exception:
                pass                          # the lazy request path still covers it
            try:
                # The transfer batch's pid index for next season, both genders
                # (~12s a gender cold, incremental across transfer edits after
                # that). Warmed at boot so the first visit to /jhsaa/transfers
                # is not the one that starts two full-gender builds under the
                # page it is trying to render.
                from app import jhsaa as _jh
                if wd.exists(DEFAULT_SEED):
                    _w = wd.load_world(DEFAULT_SEED)
                    _salt = wd.active_salt(DEFAULT_SEED)
                    for _g in ("boys", "girls"):
                        _sy = wd.jhsaa_latest_season_year(_w["id"], _g)
                        if _sy:
                            _jh.roster_pid_index(_g, _sy + 1, _salt)
            except Exception:
                pass                          # the request path's deferred warm covers it
        import threading as _threading
        _threading.Thread(target=_warm_caches_async, name="ptc-cache-warm",
                          daemon=True).start()

    @app.before_request
    def _publish_world_salt():
        # Keep the ncaa generator pinned to the active league's salt so every
        # roster/recruit built during this request matches the saved world.
        try:
            from app import world as _world
            _world.active_salt()
        except Exception:
            pass

    from .formatters import (
        flag, flags, country_name, country_abbrev, state_abbrev,
        team_logo, has_team_logo, team_logo_src,
    )
    from app.pros import is_pro as _is_pro
    app.jinja_env.filters["is_pro"] = _is_pro
    # `|cal`: a stored IDENTITY calendar year (jhsaa season years, grad years —
    # anything that keys a roster rebuild or an archive) shown on the display
    # calendar. On an ordinary save the offset is 0 and it is the identity function;
    # on a lab-integrated backdated save it subtracts the display offset. Views
    # keep identity years so data flows never shift; the template edge converts.
    app.jinja_env.filters["cal"] = wd.display_year
    app.jinja_env.filters["flag"] = flag
    app.jinja_env.filters["flags"] = flags
    app.jinja_env.filters["country_name"] = country_name
    app.jinja_env.filters["country_abbrev"] = country_abbrev
    app.jinja_env.filters["state_abbrev"] = state_abbrev
    app.jinja_env.filters["team_logo"] = team_logo
    app.jinja_env.filters["has_team_logo"] = has_team_logo
    app.jinja_env.filters["team_logo_src"] = team_logo_src
    def _ordsuffix(n):
        try:
            n = int(n)
        except (TypeError, ValueError):
            return ""
        return "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    app.jinja_env.filters["ordsuffix"] = _ordsuffix
    from app.almanac import badge_shield, profile_badges
    app.jinja_env.filters["shield"] = badge_shield
    app.jinja_env.filters["profile_badges"] = profile_badges
    from .rankings_data import crest as _crest
    app.jinja_env.globals["crest"] = _crest
    app.jinja_env.globals["photo_names"] = _photo_names

    @app.context_processor
    def _inject_chrome():
        """Everything the persistent FM shell needs on every page: grouped
        sidebar (hrefs resolved with the current universe), active item, and the
        world game-context top bar."""
        from app import worldconfig
        division, gender, label, u = _universe(request)
        lab = bool(os.environ.get("JHSAA_LAB_MODE"))
        try:
            has_game = lab or wd.exists()
        except Exception:
            has_game = False
        prog = worldconfig.user_program() if has_game and not lab else None
        active = _active_nav(request)
        source = LAB_NAV_GROUPS if lab else (NAV_GROUPS if has_game else NO_GAME_NAV_GROUPS)
        pu = f"{prog['division']}-{prog['gender']}" if prog else u   # the coached universe
        groups = []
        for glabel, items in source:
            mine = glabel == "My team"
            if mine and not prog:
                continue                           # no coached team: leave the menu out
            built = []
            for it in items:
                if it.get("sep"):
                    built.append(it)
                    continue
                a = dict(it["args"])
                if mine and it["id"] in ("roster", "schedule"):
                    a["school"] = prog["school"]
                # Pages that read no universe take no `u` (the title screen and
                # the download would only carry a stray query string).
                if it["endpoint"] not in ("title", "credits", "export_db", "onboarding"):
                    a["u"] = pu if mine else u
                built.append({**it, "href": url_for(it["endpoint"], **a)})
            groups.append((glabel, built))
        # A page can sit in two menus (a team page is "All teams", and "Roster"
        # when it is the coached team); mark the first menu that holds it.
        menu_on = next((g for g, its in groups if any(i.get("id") == active for i in its)), None)
        return {"universes": UNIVERSES, "u": u, "uni_label": label,
                "my_team": prog["school"] if prog else None,
                "nav_groups": groups, "active_nav": active, "menu_on": menu_on,
                "has_game": has_game,
                "schemes": SCHEMES, "game": _game_context()}

    # ‼️ AN ERROR PAGE IS A SCREEN TOO. The desktop window has no address bar and
    # no browser buttons, so Flask's bare "Not Found" was a dead end: the only way
    # out was to quit the game. Errors render inside the shell, with the menus
    # and Back. If the shell itself cannot be built, a plain page still links home.
    def _error_page(code, heading, body):
        try:
            return render_template("error.html", active="", code=code,
                                   heading=heading, body=body), code
        except Exception:
            return (f"<!doctype html><title>Play to Clinch</title><h1>{heading}</h1>"
                    f"<p>{body}</p><p><a href='/title'>Title screen</a></p>"), code

    @app.errorhandler(404)
    def _not_found(_e):
        return _error_page(404, "This page is not in the game",
                           "It may belong to a season, team or player that no longer exists.")

    @app.errorhandler(500)
    def _server_error(_e):
        return _error_page(500, "This page could not be opened",
                           "Nothing was changed. Go back and try again; the launch log has the detail.")

    @app.before_request
    def _prime_world():
        # Health/readiness/static must answer INSTANTLY even while the world is
        # cold — never prime here, or a cold health check holds the GIL for a
        # minute, fly marks the machine unhealthy, and it recycles (the 503 loop).
        if request.endpoint in ("health", "ready", "static"):
            return
        # A JHSAA-lab process never builds the college roster cache at all
        # (skip_college=True — see `_jhsaa_lab_mode` below), so `is_primed()`
        # can never go true here (see `/api/ready` above for why) and every
        # page would be served the cold-start loader forever. Nothing on
        # `/jhsaa-lab*` reads the college roster cache, so there is nothing
        # to prime — skip this whole mechanism in lab mode.
        if os.environ.get("JHSAA_LAB_MODE"):
            return
        if not wd.exists():
            # No league yet → first-login lands on onboarding via the dashboard.
            if request.endpoint == "dashboard":
                return redirect(url_for("onboarding"))
            return
        # League exists and is warm → prime() is an instant no-op, carry on.
        if wd.is_primed():
            wd.prime()
            return
        # Cold — but a JHSAA-only save has no college rosters to warm, so waiting
        # is waiting for something that can never happen (see JHSAA_ONLY_HTML).
        # Asked only here, on the cold path, so a healthy college save never pays
        # for the probe. 503: the save is real, this process just can't serve it.
        if wd.is_jhsaa_only():
            from markupsafe import escape
            from app.dbpath import resolve_db_path
            page = JHSAA_ONLY_HTML.replace("__PATH__", str(escape(resolve_db_path())))
            return Response(page, status=503, mimetype="text/html")
        # A JHSAA page reads its own archive, school data and high-school roster
        # builders — it never consumes the college roster cache, so making it wait
        # on a cold ~170MB college prime bought nothing but the warming shell.
        # ‼️ ORDER: this sits BELOW the JHSAA-only check above, deliberately. Placed
        # any higher it would render the high-school pages happily on a lab save
        # opened through the college route — silently browsing the wrong universe
        # through the wrong door, which is the outcome that diagnostic exists to
        # prevent. It must also stay a NAMESPACE test, never a list of endpoints:
        # there are dozens of program, player, history and tournament routes, and a
        # typed list quietly sends the next new one back through the college loader.
        if request.path.startswith("/jhsaa"):
            return
        # The hosted Clinch Report is a static site the sidecar rendered from
        # exports; serving a file reads no roster cache. Same namespace rule,
        # same position below the JHSAA-only check.
        if request.path.startswith("/clinch"):
            return
        # Cold. Decide loader vs inline by WORLD IDENTITY (the generation salt — a
        # fresh random per New League / takeover, stable within a league), NOT a
        # process flag and NOT the world row id (SQLite reuses the rowid after
        # start_new, so a brand-new takeover world reappears as id 1):
        #  • same league we've already warmed → a fast re-prime (post week advance /
        #    roster edit): the developed-roster cache stays warm, so do it inline.
        #  • a DIFFERENT league — takeover, new league, or a fresh machine — is the
        #    slow cold gen: warm in the background and answer with the loader so the
        #    URL responds now instead of blocking for a minute (the page that
        #    "wouldn't reload" after a takeover).
        cur_key = wd.active_salt()
        if not cur_key:
            # Legacy saves created before the salt column was backfilled have an
            # empty salt; fall back to the world id (stable for a continuing save —
            # rowid reuse only bites across start_new, which always sets a fresh
            # non-empty salt) so they still get the fast inline re-prime.
            w = wd.load_world()
            cur_key = str(w["id"]) if w else None
        # The title screen and the save-to-a-file download read no roster cache,
        # so they answer now. Opening the title screen also starts the warm, so
        # the league is warming while the player is still looking at the menu.
        passes = request.endpoint in ("title", "credits", "export_db")
        if cur_key and _warmed_salt["v"] == cur_key:
            if not passes:
                wd.prime()
            return
        if not _warming.is_set():
            _warming.set()

            def _warm():
                try:
                    wd.prime()
                    _warmed_salt["v"] = cur_key    # only on success → a fail retries
                finally:
                    _warming.clear()

            threading.Thread(target=_warm, name="world-warm", daemon=True).start()
        if passes:
            return
        return Response(_loading_html(), mimetype="text/html")

    @app.route("/export/db")
    def export_db():
        import sqlite3
        import tempfile
        from flask import after_this_request, send_file
        from app.dbpath import resolve_db_path

        token = os.environ.get("EXPORT_TOKEN")
        supplied = request.headers.get("Authorization", "").removeprefix("Bearer ").strip() \
            or request.args.get("token", "")
        if token and supplied != token:
            abort(404)
        src_path = resolve_db_path()
        if not os.path.exists(src_path):
            abort(404)
        parts = []
        for p in (src_path, src_path + "-wal"):
            try:
                st = os.stat(p)
                parts.append(f"{st.st_mtime_ns}-{st.st_size}")
            except OSError:
                parts.append("0")
        etag = '"' + ".".join(parts) + '"'
        if request.headers.get("If-None-Match") == etag:
            return "", 304
        fd, snap_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        if request.args.get("full"):
            src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
            dst = sqlite3.connect(snap_path)
            src.backup(dst)
            dst.close()
            src.close()
        else:
            hub_tables = ("seasons", "duals", "gtt_leagues", "gtt_franchises",
                          "gtt_players", "gtt_seasons", "gtt_duals", "gtt_hof")
            dst = sqlite3.connect(snap_path)
            dst.execute("ATTACH DATABASE ? AS src", (src_path,))
            for t in hub_tables:
                try:
                    dst.execute(f"CREATE TABLE {t} AS SELECT * FROM src.{t}")
                except sqlite3.Error:
                    continue
            dst.commit()
            dst.execute("DETACH DATABASE src")
            dst.close()

        @after_this_request
        def _cleanup(resp):
            try:
                os.unlink(snap_path)
            except OSError:
                pass
            return resp

        resp = send_file(snap_path, mimetype="application/x-sqlite3",
                         as_attachment=True, download_name="tennis.db")
        resp.headers["ETag"] = etag
        return resp

    @app.route("/title")
    def title(view="menu"):
        """The title screen: one of the owner's pictures, the game's name, and
        Continue / New game / Save a copy. The desktop game opens here. Rendered
        straight from the Jinja environment, NOT render_template: the context
        processor builds the whole shell and would touch the cold world, and
        this page has to answer before the league is warm."""
        if os.environ.get("JHSAA_LAB_MODE"):
            return redirect(url_for("jhsaa_lab"))
        from app import worldconfig
        w = wd.load_world()
        cont = None
        if w:
            try:
                prog = worldconfig.user_program()
            except Exception:
                prog = None
            cont = {"year": wd.display_base_year() + w["year"], "week": w["week"],
                    "team": prog["school"] if prog else None}
        html = app.jinja_env.get_template("title.html").render(
            cont=cont, photos=_photo_names(), view=view, about=_about(),
            pick=request.args.get("art") if request.args.get("art") in _photo_names() else None)
        return Response(html, mimetype="text/html")

    @app.route("/credits")
    def credits():
        """Credits, on a screen of their own (never on the logo). The title
        screen's picture and glass column with the credits in place of the menu."""
        return title(view="credits")

    @app.route("/start")
    def onboarding():
        from app import worldconfig
        from generators import region_preset
        from .state import all_programs_by_universe
        import secrets
        # Every band's raw {region: weight} map, so the editor can recompute live
        # effective shares when the player switches bands (not just multipliers).
        band_weights = {value: region_preset(value) for value, _ in worldconfig.BANDS}
        return render_template("onboarding.html", active="World",
                               bands=worldconfig.BANDS, band=worldconfig.name_preset(),
                               region_groups=worldconfig.region_groups(),
                               band_weights=band_weights,
                               weight_scale=worldconfig.WEIGHT_SCALE,
                               intl_share=worldconfig.intl_share(),
                               intl_share_choices=worldconfig.INTL_SHARE_CHOICES,
                               intl_cap=worldconfig.intl_cap_enabled(),
                               intl_cap_pct=round(worldconfig.intl_cap_share() * 100),
                               programs_by_universe=all_programs_by_universe(),
                               user_program=worldconfig.user_program(),
                               saved_mixes=worldconfig.saved_mixes(),
                               preset_format=worldconfig.PRESET_FORMAT,
                               preset_version=worldconfig.PRESET_VERSION,
                               default_seed=secrets.token_hex(4))

    @app.route("/world/mix/save", methods=["POST"])
    def world_mix_save():
        """Store the mix currently on screen under a name. The editor posts its own
        live state (not the persisted config) because the owner authors the grid and
        saves before any world exists."""
        from app import worldconfig
        doc = request.get_json(silent=True) or {}
        try:
            rows = worldconfig.save_mix(doc)
        except worldconfig.MixFormatError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "mixes": rows})

    @app.route("/world/mix/delete", methods=["POST"])
    def world_mix_delete():
        from app import worldconfig
        name = (request.get_json(silent=True) or {}).get("name", "")
        return jsonify({"ok": True, "mixes": worldconfig.delete_mix(name)})

    @app.route("/world/new", methods=["POST"])
    def world_new():
        from app import worldconfig
        worldconfig.set_name_preset(request.form.get("name_preset", "tennis_global"))
        worldconfig.set_intl_share(request.form.get("intl_share"))
        # International roster cap: chosen up front so the first recruiting cycle
        # respects it; year-0 rosters come into line at the first rollover.
        worldconfig.set_intl_cap(request.form.get("intl_cap") == "on")
        if (request.form.get("intl_cap_pct") or "").strip():
            worldconfig.set_intl_cap_share(request.form.get("intl_cap_pct"))
        worldconfig.set_active(request.form.getlist("divisions"), request.form.getlist("genders"))
        # Coached program (career mode). Value is "division|gender|school", or empty
        # for spectate-only. The coached universe is force-activated so it always
        # runs in detail, even if its division/gender box was left unchecked.
        prog_raw = request.form.get("user_program", "").strip()
        if prog_raw.count("|") == 2:
            pdiv, pgen, pschool = prog_raw.split("|", 2)
            worldconfig.set_user_program(pdiv, pschool, pgen)
            if worldconfig.user_program():
                worldconfig.set_active(
                    list(dict.fromkeys(worldconfig.active_divisions() + [pdiv])),
                    list(dict.fromkeys(worldconfig.active_genders() + [pgen])))
        else:
            worldconfig.clear_user_program()
        weights = {}
        for grp in worldconfig.region_groups():
            for r in grp["regions"]:
                if r.get("is_domestic"):
                    continue                      # US share is the intl_share split
                try:
                    weights[r["id"]] = float(request.form.get(f"w_{r['id']}", "0"))
                except (TypeError, ValueError):
                    pass
        worldconfig.set_region_weights(weights)
        # The world SEED is the generation salt — it drives every name, roster and
        # recruit roll. A typed seed makes the world reproducible; blank → a fresh
        # random one (so two restarts never collide). See onboarding "World seed".
        seed = request.form.get("seed", "").strip()
        wd.start_new(salt=seed or None)
        reset_all()
        return redirect(url_for("world_view"))

    @app.route("/preseason")
    def preseason_view():
        return render_template("preseason.html", active="Preseason", ps=preseason_view_data())

    @app.route("/my-program")
    def my_program():
        mp = my_program_view()
        if not mp:                      # spectator mode (or saved team gone) → pick one
            return redirect(url_for("onboarding"))
        return render_template("my_program.html", active="My Program", mp=mp)

    @app.route("/my-program/lineup", methods=["POST"])
    def my_program_lineup():
        # Hand-set the coached team's singles ladder. The school is taken from the
        # saved program, never the form, so this only ever edits your own team.
        from app import worldconfig
        from app.ncaa import build_roster, load_division
        prog = worldconfig.user_program()
        if not prog:
            return redirect(url_for("onboarding"))
        school, division, gender = prog["school"], prog["division"], prog["gender"]
        if request.form.get("action") == "reset":
            ov.clear_lineup(school)             # back to the auto ladder
            reset_lineup()
            return redirect(url_for("my_program"))
        p = load_division(division, gender).by_school(school)
        valid = {pr.pid for pr in build_roster(p)} if p else set()
        # Slot picker: one dropdown per singles court (the division's card size —
        # ncaa.lineup_size) sets the whole ladder at once (any roster player into
        # any slot — no more nudging ▲▼ one row at a time).
        from app.ncaa import lineup_size
        n = lineup_size(division)
        slots = [f"s{i}" for i in range(1, n + 1)]
        if any(request.form.get(s) for s in slots):
            pids = [request.form.get(s, "").strip() for s in slots]
            if all(pid in valid for pid in pids) and len(set(pids)) == n:
                ov.set_lineup(school, pids)     # pinned card leads; rest fall in by ability
                reset_lineup()
            return redirect(url_for("my_program"))
        # Legacy single-step nudge (kept for any old links / accessibility).
        pid = request.form.get("pid", "")
        direction = request.form.get("dir", "")
        order = [pr.pid for pr in build_roster(p)] if p else []
        if pid in order:
            i = order.index(pid)
            j = i - 1 if direction == "up" else i + 1
            if 0 <= j < len(order):
                order[i], order[j] = order[j], order[i]
                ov.set_lineup(school, order)
                reset_lineup()
        return redirect(url_for("my_program"))

    @app.route("/my-program/doubles", methods=["POST"])
    def my_program_doubles():
        # Hand-set the coached team's INDEPENDENT doubles lineup (the division's
        # doubles-line count — D1 fields 5 pairs, the rest 3). Players may be any
        # roster member, not just singles starters — a doubles specialist. School
        # comes from the saved program, so this only ever edits your own team.
        from app import worldconfig
        from app.ncaa import build_roster, load_division, dual_format
        prog = worldconfig.user_program()
        if not prog:
            return redirect(url_for("onboarding"))
        school, division, gender = prog["school"], prog["division"], prog["gender"]
        if request.form.get("action") == "reset":
            ov.clear_doubles(school)            # back to the auto pairing
            reset_lineup()
            return redirect(url_for("my_program"))
        n_d = dual_format(division).n_doubles
        slots = [x for i in range(1, n_d + 1) for x in (f"d{i}a", f"d{i}b")]
        pids = [request.form.get(s, "").strip() for s in slots]
        p = load_division(division, gender).by_school(school)
        valid = {pr.pid for pr in build_roster(p)} if p else set()
        if all(pid in valid for pid in pids) and len(set(pids)) == 2 * n_d:
            ov.set_doubles(school, pids)
            reset_lineup()
        return redirect(url_for("my_program"))

    @app.route("/my-program/offers")
    def my_offers():
        off = job_offers()
        if not off:
            return redirect(url_for("onboarding"))
        return render_template("my_offers.html", active="My Program", off=off)

    @app.route("/my-program/offers/accept", methods=["POST"])
    def my_offers_accept():
        # Take a new job. Opt-in only; the chosen offer must be on the live slate.
        from app import worldconfig
        prog = worldconfig.user_program()
        if not prog:
            return redirect(url_for("onboarding"))
        gender = prog["gender"]
        new_div = request.form.get("division", "")
        new_school = request.form.get("school", "")
        off = job_offers() or {}
        if off.get("available") and any(o["school"] == new_school and o["division"] == new_div
                                        for o in off.get("offers", [])):
            rep = my_season_report() or {}
            worldconfig.push_coach_seat({          # archive the seat you're leaving
                "year": rep.get("year"), "division": prog["division"],
                "school": prog["school"], "gender": gender,
                "wins": rep.get("wins"), "losses": rep.get("losses"),
                "verdict": rep.get("verdict"), "finish": rep.get("pi_rank")})
            worldconfig.set_user_program(new_div, new_school, gender)
            worldconfig.set_active(                # the new universe must run in detail
                list(dict.fromkeys(worldconfig.active_divisions() + [new_div])),
                list(dict.fromkeys(worldconfig.active_genders() + [gender])))
            reset_all()
        return redirect(url_for("my_program"))

    @app.route("/my-program/report")
    def my_report():
        rep = my_season_report()
        if not rep:
            return redirect(url_for("onboarding"))
        return render_template("my_report.html", active="My Program", rep=rep)

    @app.route("/my-program/schedule")
    def my_schedule():
        plan = my_schedule_plan()
        if not plan:
            return redirect(url_for("onboarding"))
        return render_template("my_schedule.html", active="My Program", plan=plan)

    @app.route("/my-program/schedule/edit", methods=["POST"])
    def my_schedule_edit():
        # Re-opponent a non-conference dual — preseason only, coached team only.
        from app import worldconfig
        prog = worldconfig.user_program()
        if not prog:
            return redirect(url_for("onboarding"))
        division, gender, school = prog["division"], prog["gender"], prog["school"]
        sid = sm.get_or_create(division, gender, seed=wd.current_year_seed())
        if wd.load_world()["week"] == 0:            # planning locks once the season starts
            dual_id = request.form.get("dual_id", type=int)
            action = request.form.get("action", "")
            if dual_id and action == "swap":
                sm.swap_nonconf_opponent(sid, dual_id, school,
                                         request.form.get("opponent", ""), division, gender)
            elif dual_id and action == "home":
                sm.set_nonconf_home(sid, dual_id, school, request.form.get("home") == "1")
            reset_all()
        return redirect(url_for("my_schedule"))

    @app.route("/world")
    def world_view():
        from app import worldconfig
        return render_template("world.html", active="World", hub=world_hub(), crest=crest,
                               box_stats=worldconfig.box_stats_enabled(),
                               full_engine=worldconfig.match_fidelity() == "full",
                               hs_sim=worldconfig.jhsaa_sim(),
                               intl_cap=worldconfig.intl_cap_enabled(),
                               intl_cap_pct=round(worldconfig.intl_cap_share() * 100))

    @app.route("/world/intl-cap", methods=["POST"])
    def world_intl_cap():
        # Per-save international roster cap (owner request 2026-12). The switch and
        # the size are separate fields so the size can be changed without toggling.
        # Recruiting honours it from the next signing; rosters are brought under it
        # at the next year rollover (no grandfathering).
        from app import worldconfig
        if "on" in request.form:
            worldconfig.set_intl_cap(request.form.get("on") == "1")
        if request.form.get("pct", "").strip():
            worldconfig.set_intl_cap_share(request.form.get("pct"))
        return redirect(request.referrer or url_for("world_view"))

    @app.route("/world/jhsaa-sim", methods=["POST"])
    def world_jhsaa_sim():
        # Per-save switch (owner rule 2026-11): does THIS save's college advance
        # also simulate Jefferson's high-school season? Off is the college game.
        # It only decides what the NEXT week-0 does — a season already archived
        # stays archived, and a class already on the board is not rebuilt.
        from app import worldconfig
        worldconfig.set_jhsaa_sim(request.form.get("on") == "1")
        return redirect(request.referrer or url_for("world_view"))

    @app.route("/world/boxstats", methods=["POST"])
    def world_boxstats():
        # Per-save switch for per-match box stats on season duals (outcomes are
        # untouched either way — off just means scoreline-only persistence).
        from app import worldconfig
        worldconfig.set_box_stats(request.form.get("on") == "1")
        return redirect(request.referrer or url_for("world_view"))

    @app.route("/world/fidelity", methods=["POST"])
    def world_fidelity():
        # Per-save switch for match fidelity. "full" resolves every point (slow,
        # offline-calibration use); "fast" is the tuned production model. Read at
        # sim time, so flipping it applies from the next dual on.
        from app import worldconfig
        worldconfig.set_match_fidelity(request.form.get("full") == "1")
        return redirect(request.referrer or url_for("world_view"))

    @app.route("/world/advance", methods=["POST"])
    def world_advance():
        """THE advance control — the only route in the app that moves a season
        forward. Every surface that offers "advance" posts here (see the rule in
        docs/AAR-universe-desync-season-hub-advance.md): a second endpoint that
        stepped one universe on its own is what forked a save into universes
        sitting at different weeks. Pass `back=1` to return to the referring page
        instead of the World hub."""
        if not _advance_lock.acquire(blocking=False):
            # An advance is already in flight (double-click, a slow first request
            # plus a retry, two tabs) — drop this duplicate rather than opening a
            # second SQLite writer against the transaction the first request
            # already holds open. The in-flight advance already covers this click.
            if request.form.get("back") or request.args.get("back"):
                return redirect(request.referrer or url_for("world_view"))
            return redirect(url_for("world_view"))
        try:
            import app.honors as honors
            if not wd.exists():
                # No world: a standalone season (dev / tests) is self-contained — there
                # is no other universe to fall out of step with, and no world to build.
                division, gender, _label, _u = _universe(request)
                sm.advance(sm.get_or_create(division, gender, seed=wd.current_year_seed()))
            else:
                # Once the active seasons are complete, hold at the awards step until honors
                # are stamped for every ACTIVE universe (don't wait on a dormant one, whose
                # honors never stamp — that would jam a single-gender save here forever).
                year = wd.display_base_year() + wd.load_world()["year"]
                pending = (wd.season_complete()
                           and not all(honors.has_season(year, d, g) for (d, g) in wd._active_unis()))
                if not pending:
                    wd.advance_week()
        finally:
            _advance_lock.release()
        if request.form.get("back") or request.args.get("back"):
            return redirect(request.referrer or url_for("world_view"))
        return redirect(url_for("world_view"))

    @app.route("/world/resync", methods=["POST"])
    def world_resync():
        # Repair a save whose universes fell out of step (the Season Hub's advance
        # used to step one alone): catch the laggards up to the furthest-along one.
        # No reset_all() — like `advance_week`, this only plays more duals, and the
        # result caches are keyed by completed-dual count, so they self-invalidate.
        wd.resync_universes()
        return redirect(request.referrer or url_for("world_view"))

    @app.route("/world/awards", methods=["POST"])
    def world_awards():
        stamp_world_honors()
        return redirect(request.referrer or url_for("world_view"))

    @app.route("/fall-portal")
    def fall_portal():
        # Review the post-ITA reshuffle: redirect a rider, add one the sim missed,
        # or drop one, then commit. If we're holding in the portal but nothing's been
        # proposed yet (e.g. the user navigated here directly), generate the slate.
        w = wd.load_world()
        year = w["year"] if w else 0
        if w and wd._all_in_fall_portal(DEFAULT_SEED, w) and not ov.get_proposals(year):
            wd.run_fall_portal()
        try:
            page = int(request.args.get("page", 1))
        except (ValueError, TypeError):
            page = 1
        from .pagination import per_page_arg
        from .state import PRESEASON_PORTAL_PER_PAGE
        per = per_page_arg(request.args.get("per"), PRESEASON_PORTAL_PER_PAGE)
        q = (request.args.get("q", "") or "").strip()
        return render_template("fall_portal.html", active="World",
                               fp=fall_portal_view(page=page, per_page=per, q=q),
                               crest=crest)

    def _fp_return():
        """Redirect back to the fall portal with the SAME page / page-size / search an
        action was fired from, so editing a row (redirect/drop/sign/add) doesn't throw
        you to the top or reset your view. The fall slate isn't gender-filtered — the
        drop form's `gender` field is the player's own (for set_status), never a
        view filter."""
        args = {}
        for k in ("page", "per", "q"):
            v = (request.form.get(k, "") or "").strip()
            if v:
                args[k] = v
        return redirect(url_for("fall_portal", **args))

    @app.route("/fall-portal/approve", methods=["POST"])
    def fall_portal_approve():
        # Keep/drop riders (cascades follow their rider, so only riders toggle).
        w = wd.load_world()
        year = w["year"] if w else 0
        action = request.form.get("action", "")
        if action == "reject_all":
            for r in ov.get_proposals(year):
                if r["cascade_from"] is None and r["status"] != "rejected":
                    ov.set_status(year, r["gender"], r["pid"], "rejected")
        elif action == "approve_all":
            for r in ov.get_proposals(year):
                if r["cascade_from"] is None and r["status"] == "rejected":
                    ov.set_status(year, r["gender"], r["pid"], "proposed")
        else:
            pid, gender = request.form.get("pid", ""), request.form.get("gender", "")
            if pid and gender:
                ov.set_status(year, gender, pid, request.form.get("status", "rejected"))
            return _fp_return()          # single-row drop: stay on the current page
        return redirect(url_for("fall_portal"))

    @app.route("/fall-portal/redirect", methods=["POST"])
    def fall_portal_redirect():
        pid, dest = request.form.get("pid", "").strip(), request.form.get("dest", "").strip()
        if pid and dest:
            wd.redirect_fall_portal_mover(DEFAULT_SEED, pid, dest)
        return _fp_return()

    def _portal_add_pids():
        """Resolve the add form into pids: an explicit `pid`, plus every name in the
        `player` field — comma- or newline-separated, so a whole list of players can
        be added in ONE submit instead of one form round-trip each."""
        pids = []
        pid = request.form.get("pid", "").strip()
        if pid:
            pids.append(pid)
        raw = request.form.get("player", "")
        for name in (n.strip() for chunk in raw.split("\n") for n in chunk.split(",")):
            if not name:
                continue
            hits = search_players(name).get("players", [])
            if hits:
                pids.append(hits[0]["pid"])
        return pids

    @app.route("/fall-portal/add", methods=["POST"])
    def fall_portal_add():
        dest = request.form.get("dest", "").strip() or None
        for pid in _portal_add_pids():
            wd.add_fall_portal_mover(DEFAULT_SEED, pid, dest)
        return _fp_return()

    @app.route("/fall-portal/apply", methods=["POST"])
    def fall_portal_apply():
        # Batch-edit the slate in ONE submit: every rider row's staged destination
        # change becomes a redirect, every checked row a drop — instead of one form
        # round-trip per player.
        w = wd.load_world()
        if not w:
            return _fp_return()
        year = w["year"]
        for k, v in request.form.items():
            if k.startswith("dest_") and v.strip():
                pid = k[5:]
                if v.strip() != request.form.get("cur_" + pid, "").strip():
                    wd.redirect_fall_portal_mover(DEFAULT_SEED, pid, v.strip())
            elif k.startswith("drop_") and v:
                ov.set_status(year, v, k[5:], "rejected")   # value carries the gender
        return _fp_return()

    @app.route("/fall-portal/pro-sign", methods=["POST"])
    def fall_portal_pro_sign():
        pid = request.form.get("pid", "")
        dest = request.form.get("dest", "")           # blank -> unsign (back to free agent)
        args = {}
        page = (request.form.get("page", "") or "").strip()
        if page:
            args["page"] = page
        if pid:
            w = wd.load_world()
            cyc = f"{w['year']}-fall" if w else None
            r = wd.sign_pro(DEFAULT_SEED, pid, dest, cycle_key=cyc)
            if not r.get("ok") and dest.strip():
                args["signerr"] = r.get("error", "Could not sign that pro.")
        return redirect(url_for("fall_portal", **args))

    @app.route("/fall-portal/commit", methods=["POST"])
    def fall_portal_commit():
        # Commit resolves the whole kept slate (sim picks + your edits/adds) and
        # applies it — relocations, two-stint history, cascade and all.
        # Only while the season is HELD on the portal. The page is in the
        # Recruiting menu all year (read-only outside its week), and a commit in
        # mid-season would stamp a second "fall" move onto a season already played.
        w = wd.load_world()
        if not (w and wd._all_in_fall_portal(DEFAULT_SEED, w)):
            return redirect(url_for("fall_portal"))
        wd.commit_fall_portal()
        return redirect(url_for("season_hub"))

    @app.route("/preseason-portal")
    def preseason_portal():
        # The week-0 misallocation reshuffle: move players who are too good for their
        # division (the first-launch D3/D4 over-allocation) to a fitting program before
        # the season opens. Seeds the slate on first visit if nothing's proposed yet.
        w = wd.load_world()
        if w and w["week"] == 0 and not ov.ps_get_proposals(w["year"]):
            wd.run_preseason_portal()
        gender = request.args.get("gender", "all")
        try:
            page = int(request.args.get("page", 1))
        except (ValueError, TypeError):
            page = 1
        from .pagination import per_page_arg
        from .state import PRESEASON_PORTAL_PER_PAGE
        per = per_page_arg(request.args.get("per"), PRESEASON_PORTAL_PER_PAGE)
        q = (request.args.get("q", "") or "").strip()
        return render_template("preseason_portal.html", active="Preseason",
                               pp=preseason_portal_view(gender=gender, page=page,
                                                        per_page=per, q=q), crest=crest)

    def _pp_return():
        """Redirect back to the portal with the SAME page / page-size / search + gender
        FILTER the action was fired from, so editing a row (redirect/sign/drop/add)
        doesn't bounce you to page 1. Reads the explicit current-filter field `fg` in
        preference to `gender`: the single-row drop carries `gender` as the PLAYER's
        own gender (ps_set_status needs it), which is NOT the active filter — using it
        would collapse an 'All' slate to one gender."""
        args = {}
        g = (request.form.get("fg") or request.form.get("gender") or "").strip()
        if g:
            args["gender"] = g
        for k in ("page", "per", "q"):
            v = (request.form.get(k, "") or "").strip()
            if v:
                args[k] = v
        return redirect(url_for("preseason_portal", **args))

    @app.route("/preseason-portal/rescan", methods=["POST"])
    def preseason_portal_rescan():
        wd.rescan_preseason_portal()
        return redirect(url_for("preseason_portal"))

    @app.route("/preseason-portal/cap", methods=["POST"])
    def preseason_portal_cap_set():
        from app import worldconfig
        worldconfig.set_preseason_portal_cap(request.form.get("cap", ""))
        wd.rescan_preseason_portal()          # re-scan with the new per-gender cap
        return redirect(url_for("preseason_portal"))

    @app.route("/preseason-portal/pros", methods=["POST"])
    def preseason_portal_pros_set():
        from app import worldconfig
        worldconfig.set_pros_per_cycle(request.form.get("pros", ""))   # even, per gender
        return redirect(url_for("preseason_portal"))

    @app.route("/preseason-portal/pro-sign", methods=["POST"])
    def preseason_portal_pro_sign():
        pid = request.form.get("pid", "")
        dest = request.form.get("dest", "")           # blank -> unsign (back to free agent)
        args = {"gender": request.form.get("gender", "all")}
        page = (request.form.get("page", "") or "").strip()
        if page:
            args["page"] = page
        if pid:
            r = wd.sign_pro(DEFAULT_SEED, pid, dest)
            if not r.get("ok") and dest.strip():
                args["signerr"] = r.get("error", "Could not sign that pro.")
        return redirect(url_for("preseason_portal", **args))

    @app.route("/preseason-portal/approve", methods=["POST"])
    def preseason_portal_approve():
        w = wd.load_world()
        year = w["year"] if w else 0
        action = request.form.get("action", "")
        if action == "reject_all":
            for r in ov.ps_get_proposals(year):
                if r["cascade_from"] is None and r["status"] != "rejected":
                    ov.ps_set_status(year, r["gender"], r["pid"], "rejected")
        elif action == "approve_all":
            for r in ov.ps_get_proposals(year):
                if r["cascade_from"] is None and r["status"] == "rejected":
                    ov.ps_set_status(year, r["gender"], r["pid"], "proposed")
        else:
            pid, gender = request.form.get("pid", ""), request.form.get("gender", "")
            if pid and gender:
                ov.ps_set_status(year, gender, pid, request.form.get("status", "rejected"))
            return _pp_return()          # single-row drop: stay on the current page
        return redirect(url_for("preseason_portal"))

    @app.route("/preseason-portal/redirect", methods=["POST"])
    def preseason_portal_redirect():
        pid, dest = request.form.get("pid", "").strip(), request.form.get("dest", "").strip()
        if pid and dest:
            wd.redirect_preseason_portal_mover(DEFAULT_SEED, pid, dest)
        return _pp_return()

    @app.route("/preseason-portal/add", methods=["POST"])
    def preseason_portal_add():
        dest = request.form.get("dest", "").strip() or None
        for pid in _portal_add_pids():
            wd.add_preseason_portal_mover(DEFAULT_SEED, pid, dest)
        return _pp_return()

    @app.route("/preseason-portal/apply", methods=["POST"])
    def preseason_portal_apply():
        # Batch-edit the slate in ONE submit (staged redirects + checked drops) —
        # the pre-season mirror of /fall-portal/apply.
        w = wd.load_world()
        if not w:
            return _pp_return()
        year = w["year"]
        for k, v in request.form.items():
            if k.startswith("dest_") and v.strip():
                pid = k[5:]
                if v.strip() != request.form.get("cur_" + pid, "").strip():
                    wd.redirect_preseason_portal_mover(DEFAULT_SEED, pid, v.strip())
            elif k.startswith("drop_") and v:
                ov.ps_set_status(year, v, k[5:], "rejected")
        return _pp_return()

    @app.route("/preseason-portal/commit", methods=["POST"])
    def preseason_portal_commit():
        wd.commit_preseason_portal()
        return redirect(url_for("preseason_portal"))

    @app.route("/")
    def dashboard():
        division, gender, label, u = _universe(request)
        return render_template("dashboard.html", active="Dashboard", u=u, uni_label=label,
                               d=dashboard_view(division, gender))

    @app.route("/data")
    def data_portal():
        division, gender, label, u = _universe(request)
        return render_template("data_portal.html", active="Data", u=u, uni_label=label,
                               portal=data_portal_view(division, gender))

    # ---- THE CLINCH REPORT, HOSTED (owner request 2026-09) --------------------
    # `analytics/site/` served under /clinch/, built in-process from the same
    # export bytes /research/export downloads, through the deferred-job idiom
    # (a render is minutes of CPU; the app has one request thread). See
    # `app/clinch.py`.
    from app import clinch as _clinch
    from flask import send_from_directory

    @app.route("/clinch/manage", methods=["GET"])
    def clinch_manage():
        world = wd.load_world(DEFAULT_SEED)
        default_year = wd.jhsaa_season_year(world) if world else 2027
        with _jh_jobs_lock:
            building = ("clinch", "build") in _jh_jobs
        info = _clinch.build_info()
        return render_template("clinch_manage.html", active="Tools",
                               default_year=default_year, cached=_clinch.cached_seasons(),
                               info=info, ready=_clinch.site_ready(),
                               behind=_clinch.seasons_behind(info, default_year),
                               building=building, max_seasons=_clinch.MAX_SEASONS,
                               error=request.args.get("error", ""))

    @app.route("/clinch/build", methods=["POST"])
    def clinch_build():
        try:
            year = int(request.form.get("year", ""))
            seasons = int(request.form.get("seasons", "1"))
        except ValueError:
            abort(400, "Year and seasons must be numbers.")
        genders = tuple(g for g in _clinch.GENDERS if request.form.get(f"g_{g}") == "on") \
            or _clinch.GENDERS
        kw = dict(year=year, seasons=seasons, genders=genders,
                  player_pages=request.form.get("player_pages") == "on",
                  classification=request.form.get("classification", "all") or "all",
                  refresh=request.form.get("refresh") == "on")
        _jh_deferred(("clinch", "build"), lambda: _clinch.build(**kw), wait=0.05)
        return redirect(url_for("clinch_home"))

    @app.route("/clinch/")
    @app.route("/clinch/<path:subpath>")
    def clinch_home(subpath: str = "index.html"):
        key = ("clinch", "build")
        with _jh_jobs_lock:
            job = _jh_jobs.get(key)
        if job is not None:
            if not job["ev"].is_set():
                return _jh_building("the Clinch Report")
            _jh_job_pop(key)
            if job["error"]:
                return redirect(url_for("clinch_manage", error=job["error"]))
        if not _clinch.site_ready():
            return redirect(url_for("clinch_manage"))
        return send_from_directory(str(_clinch.SITE), subpath)

    @app.route("/research/export", methods=["GET", "POST"])
    def research_export():
        """Browser-native research download; simulation state is never modified."""
        if request.method == "GET":
            world = wd.load_world(DEFAULT_SEED)
            default_year = wd.display_year(wd.jhsaa_season_year(world)) if world else 2027
            return render_template("research_export.html", active="Tools",
                                   default_year=default_year)
        from app.research_export import ExportError, export_zip, export_zip_bulk
        family = request.form.get("scope", "jhsaa").strip().lower()
        # The form speaks DISPLAYED years (a backdated save's user thinks in
        # them); the export engine and its zips stay on identity calendar years,
        # so the corpus stays continuous across the lab-to-college integration.
        # A backdated save's earliest seasons display well before 2020, so the
        # sanity bounds apply to the IDENTITY year (displayed + offset), never
        # the typed number. The download filename keeps the year the user typed.
        _off = wd.display_offset()
        try:
            year = int(request.form.get("year", ""))
            if not 2020 <= year + _off <= 2200:
                raise ValueError
        except ValueError:
            abort(400, "Year is outside this save's archive range.")
        gender = request.form.get("gender", "girls" if family == "jhsaa" else "men")
        both_genders = request.form.get("both_genders") == "on"
        year_to_raw = request.form.get("year_to", "").strip()
        extra = ({"division": request.form.get("division", "D1")} if family == "college"
                 else {"classification": request.form.get("classification", "all")})

        if not both_genders and not year_to_raw:
            # Single (year, gender) — unchanged, ordinary single-scope download.
            try:
                bundle = export_zip(family, year=year + _off, gender=gender, **extra)
            except ExportError as exc:
                abort(400, str(exc))
            filename = f"play-to-clinch-{family}-{year}-{gender}.zip"
            return send_file(bundle, mimetype="application/zip", as_attachment=True,
                             download_name=filename, max_age=0)

        # Bulk: both genders and/or a year range, one zip, folders per scope.
        year_to = year
        if year_to_raw:
            try:
                year_to = int(year_to_raw)
                if not (year <= year_to and 2020 <= year_to + _off <= 2200):
                    raise ValueError
            except ValueError:
                abort(400, "End year must be a valid year on or after the start year.")
        genders = (["girls", "boys"] if family == "jhsaa" else ["men", "women"]) \
            if both_genders else [gender]
        years = [y + _off for y in range(year, year_to + 1)]
        if len(years) * len(genders) > 120:
            abort(400, "That range is too large for one export — narrow the years or genders.")
        try:
            bundle, summary = export_zip_bulk(family, years=years, genders=genders, **extra)
        except ExportError as exc:
            abort(400, str(exc))
        if not summary["included"]:
            abort(400, "Nothing archived matches that range — nothing to export.")
        span = f"{year}" if year == year_to else f"{year}-{year_to}"
        gtag = "both" if both_genders else gender
        filename = f"play-to-clinch-{family}-{span}-{gtag}.zip"
        return send_file(bundle, mimetype="application/zip", as_attachment=True,
                         download_name=filename, max_age=0)

    @app.route("/export/data_portal.json")
    def export_data_portal():
        token = os.environ.get("EXPORT_TOKEN")
        supplied = request.headers.get("Authorization", "").removeprefix("Bearer ").strip() \
            or request.args.get("token", "")
        if token and supplied != token:
            abort(404)
        from app import worldconfig
        universes = []
        for _u, division, gender, label in UNIVERSES:
            if not worldconfig.is_active(division, gender):
                continue
            try:
                portal = data_portal_view(division, gender)
            except Exception:
                continue
            universes.append({
                "division": division.lower(), "gender": gender,
                "label": label,
                **{k: portal[k] for k in (
                    "phase", "current_week", "total_weeks",
                    "programs", "conferences", "players",
                    "completed_duals", "total_duals",
                    "live_rankings", "player_leaders",
                    "standings_leaders", "recent", "upcoming",
                    "top_prospects", "has_live_results",
                    "conf_power", "prestige_board")},
            })
        return jsonify({"universes": universes})

    def _archived_rankings(season, division, gender, label, u, view, scope, season_opts):
        """Serve a PAST season's final CTA boards from the archive (stamped when
        that season's conference tournaments ended) through the same view/scope
        chrome as the live page. Conference/tier/min-matches filters don't apply —
        the final board is a frozen artifact, not a live query."""
        from app import rankings_archive
        from app.scout_intel import US_REGION_ORDER
        rows = rankings_archive.board(season, division, gender, view)
        common = dict(active="Rankings", mode=view, view=view, scope=scope,
                      archive=True, season=season, season_opts=season_opts,
                      conferences=["All"], tiers=["All"], conf="All", tier="All",
                      sort="Rank", u=u, uni_label=label, division=division, minm=3)
        if scope == "regional":
            groups = {}
            for r in rows:
                if r["region"]:
                    groups.setdefault(r["region"], []).append(r)
            regions = [(reg, groups[reg][:10]) for reg in US_REGION_ORDER if groups.get(reg)]
            return render_template("rankings.html", regions=regions, **common)
        if scope == "newcomer":
            rows = [r for r in rows if wd._base_class(r.get("cls") or "") == "Fr"][:50]
        return render_template("rankings.html", arows=rows, **common)

    @app.route("/rankings")
    def rankings():
        division, gender, label, u = _universe(request)
        conf = request.args.get("conf", "All")
        view = request.args.get("view", "teams")
        scope = request.args.get("scope", "national")
        if view == "regional":       # legacy URLs from before scopes existed
            view, scope = "teams", "regional"
        if view not in ("teams", "singles", "doubles"):
            view = "teams"
        if scope not in ("national", "regional", "newcomer"):
            scope = "national"
        # Newcomer is a D1, SINGLES-only freshman board (owner rule — the real ITA
        # only runs newcomer rankings for D1; ours restricts to freshmen).
        if scope == "newcomer" and (view != "singles" or division != "D1"):
            scope = "national"

        # Season select: the current year is the LIVE board; past years serve the
        # final rankings stamped when that season's conference tournaments ended.
        from app import rankings_archive
        cur_year = wd.display_base_year() + (wd.load_world()["year"] if wd.exists() else 0)
        past_years = [y for y in rankings_archive.years(division, gender) if y != cur_year]
        season_opts = [cur_year] + past_years
        try:
            season = int(request.args.get("season", cur_year))
        except (ValueError, TypeError):
            season = cur_year
        if season in past_years:
            return _archived_rankings(season, division, gender, label, u, view, scope,
                                      season_opts)
        season = cur_year
        # National field sizes, CTA-style: teams 75/50, singles 125/75, doubles 60/40 (D2 smaller).
        small = division == "D2"
        if view in ("singles", "doubles"):
            try:
                minm = int(request.args.get("minm", 3))
            except (ValueError, TypeError):
                minm = 3
            minm = max(1, min(30, minm))
            common = dict(active="Rankings", mode=view, view=view, scope=scope,
                          conferences=conferences_for(division, gender), tiers=["All"],
                          conf=conf, tier="All", sort="Rank", u=u, uni_label=label,
                          minm=minm, division=division, archive=False,
                          season=season, season_opts=season_opts)
            if scope == "regional":
                from .state import regional_player_rows
                regions = regional_player_rows(division, gender, view, min_matches=minm)
                return render_template("rankings.html", regions=regions, **common)
            if scope == "newcomer":
                from .state import newcomer_ranking_rows
                prows = newcomer_ranking_rows(division, gender, min_matches=minm)
                prows = [r for r in prows if conf == "All" or r["conf"] == conf]
                p = paginate(prows, request.args.get("page", 1))
                return render_template("rankings.html", p=p, prows=p.items,
                                       total=len(prows), matches=len(prows), **common)
            prows = (singles_ranking_rows if view == "singles"
                     else doubles_ranking_rows)(division, gender, min_matches=minm)
            limit = ({"singles": 75, "doubles": 40} if small
                     else {"singles": 125, "doubles": 60})[view]
            prows = [r for r in prows if conf == "All" or r["conf"] == conf][:limit]
            p = paginate(prows, request.args.get("page", 1))
            return render_template("rankings.html", p=p, prows=p.items,
                                   total=len(prows), matches=len(prows), **common)
        if scope == "regional":
            from .state import regional_ranking_rows
            regions = regional_ranking_rows(division, gender)
            return render_template(
                "rankings.html", active="Rankings", mode="regional", view="teams",
                scope="regional", regions=regions,
                conferences=conferences_for(division, gender), tiers=["All"],
                conf=conf, tier="All", sort="Rank", u=u, uni_label=label, division=division,
                archive=False, season=season, season_opts=season_opts,
            )
        tier = request.args.get("tier", "All")
        sort = request.args.get("sort", "Rank")
        limit = 50 if small else 75
        rows = ranking_rows(division, gender)[:limit]
        total = len(rows)
        tiers = ["All"] + sorted({r.tier for r in rows})
        filtered = [r for r in rows
                    if (conf == "All" or r.conf == conf) and (tier == "All" or r.tier == tier)]
        if sort == "Power Index":
            filtered = sorted(filtered, key=lambda r: r.pi, reverse=True)
        elif sort == "APR":
            filtered = sorted(filtered, key=lambda r: r.apr, reverse=True)
        elif sort == "Power 6":
            filtered = sorted(filtered, key=lambda r: r.p6, reverse=True)
        p = paginate(filtered, request.args.get("page", 1))
        return render_template(
            "rankings.html", active="Rankings", mode="teams", view="teams", scope="national",
            p=p, rows=p.items,
            total=total, matches=len(filtered), conferences=conferences_for(division, gender),
            tiers=tiers, conf=conf, tier=tier, sort=sort, u=u, uni_label=label,
            division=division, archive=False, season=season, season_opts=season_opts,
        )

    @app.route("/polls")
    def polls_page():
        from app import polls as pollmod
        division, uni_gender, label, u = _universe(request)
        gender = request.args.get("gender", uni_gender)
        if gender not in ("men", "women"):
            gender = "men"
        which = request.args.get("poll", "media")
        if which not in ("media", "coaches"):
            which = "media"
        scope = request.args.get("scope", "national")
        div = scope if scope in ("D1", "D2", "D3", "D4") else None
        p = pollmod.poll(wd.current_year_seed(), gender, which, division=div)
        return render_template("polls.html", active="Rankings", u=u, gender=gender,
                               which=which, scope=(div or "national"), poll=p, crest=crest,
                               labels=pollmod.POLL_LABELS)

    @app.route("/staff-search")
    def staff_search_page():
        division, uni_gender, label, u = _universe(request)
        gender = request.args.get("gender", uni_gender)
        if gender not in ("men", "women", "all"):
            gender = uni_gender
        div_f = request.args.get("div", "All")
        role = request.args.get("role", "both")
        if role not in ("head", "assistant", "both"):
            role = "both"
        sort = request.args.get("sort", "overall")
        q = request.args.get("q", "")
        res = staff_search(gender, division=div_f, role=role, sort=sort, q=q)
        pg = paginate(res["rows"], request.args.get("page", 1))
        return render_template("staff_search.html", active="Management",
                               rows=pg.items, p=pg, total=len(res["rows"]), hc_bar=res["hc_bar"],
                               gender=gender, div_f=div_f, role=role, sort=sort, q=q,
                               u=u, uni_label=label, crest=crest,
                               divisions=["All", "D1", "D2", "D3", "D4"],
                               genders=[("men", "Men"), ("women", "Women"), ("all", "Both")],
                               roles=[("both", "Head + Assistants"), ("head", "Head coaches"),
                                      ("assistant", "Assistants")])

    @app.route("/coach/<coach_id>")
    def coach(coach_id):
        division, gender, label, u = _universe(request)
        c = get_coach(coach_id)
        if not c:
            abort(404)
        div = c.get("division", division)
        gen = c.get("gender", gender)
        honor_years = coach_career_honors(div, gen, coach_id)
        career = coach_career_table(coach_id)
        import app.coachreg as coachreg
        career_path = list(reversed(coachreg.assignments(coach_id)))
        player_awards = coach_player_awards(coach_id)
        # Staff at the coach's current school — the in-staff swap targets.
        staff = coaching_staff(div, gen, c["school"]) if c.get("school") else []
        # Move target: any program in ANY division/gender, as a Gender→Conference→School
        # cascade instead of one dropdown of every program.
        move_tree = coach_move_tree() if c.get("school") else {"men": [], "women": []}
        return render_template("coach.html", active="Teams", c=c, honor_years=honor_years,
                               career=career, player_awards=player_awards, staff=staff,
                               career_path=career_path,
                               move_tree=move_tree, crest=crest, u=u, uni_label=label)

    @app.route("/coach/<coach_id>/move", methods=["POST"])
    def coach_move(coach_id):
        import app.coachreg as coachreg
        c = coachreg.get(coach_id)
        if not c or not c.get("school"):
            abort(404)
        u = request.form.get("u", "D1-men")
        tgt = request.form.get("target", "")     # staff swap: "division|gender|school|role"
        if tgt:
            try:
                d2, g2, s2, r2 = tgt.split("|")
            except ValueError:
                return redirect(url_for("coach", coach_id=coach_id, u=u))
        else:                                    # cross-program move (ANY universe)
            dest = request.form.get("dest_school", "")
            r2 = request.form.get("dest_role", "head")
            if "|" in dest:                      # "division|gender|school" — move anywhere
                d2, g2, s2 = dest.split("|", 2)
            else:                                # plain school name — same universe
                s2, d2, g2 = dest, c["division"], c["gender"]
        if not s2:
            return redirect(url_for("coach", coach_id=coach_id, u=u))
        # Never create a seat for a program that is not in the named division
        # (owner review 2026-12): a bare name typed from another division used
        # to generate a phantom seat there and move the coach into it.
        from app.ncaa import load_division as _load_div
        try:
            real = _load_div(d2, g2).by_school(s2) is not None
        except Exception:
            real = False
        if not real:
            back = request.form.get("next") or ""
            return redirect(back if back.startswith("/desk")
                            else url_for("coach", coach_id=coach_id, u=u))
        # Ensure the destination seat row exists (generate it if never viewed — a
        # vacant/retired seat row already exists and is left alone), then move:
        # swap if the target is occupied, just fill it if it's vacant (no demotion).
        from app import coachgen
        coachgen.ensure(d2, g2, s2, r2)
        move_year = wd.display_base_year() + (wd.load_world()["year"] if wd.exists() else 0)
        coachreg.move_to(coach_id, g2, d2, s2, r2, year=move_year)
        reset_all()
        if (request.form.get("next") or "").startswith("/desk"):
            return redirect(request.form["next"])
        if request.form.get("back") == "editor":     # invoked from the Editor — stay there
            return redirect(url_for("editor", u=u, conf=request.form.get("conf", "All"),
                                    school=request.form.get("ed_school", c["school"])))
        return redirect(url_for("coach", coach_id=coach_id, u=u))

    @app.route("/coach/<coach_id>/retire", methods=["POST"])
    def coach_retire(coach_id):
        import app.coachreg as coachreg
        c = coachreg.get(coach_id)
        u = request.form.get("u", "D1-men")
        coachreg.retire(coach_id)
        reset_all()
        if (request.form.get("next") or "").startswith("/desk"):
            return redirect(request.form["next"])
        if request.form.get("back") == "editor":
            return redirect(url_for("editor", u=u, conf=request.form.get("conf", "All"),
                                    school=request.form.get("ed_school", c["school"] if c else "")))
        return redirect(url_for("coach", coach_id=coach_id, u=u))

    @app.route("/awards")
    def awards():
        division, gender, label, u = _universe(request)
        aw = season_awards(division, gender)
        coty = coach_honor_records(division, gender)
        coach_awards = {
            "national": next((r for r in coty if r["award"] == "national_coty"), None),
            "national_asst": [r for r in coty if r["award"] == "national_asst_coty"],
            "conference": sorted((r for r in coty if r["award"] == "conf_coty"),
                                 key=lambda r: r["label"]),
        }
        sid = sm.get_or_create(division, gender, seed=wd.current_year_seed())
        s = sm.load_season(sid)
        final = aw.get("concluded", False)      # honors are only named once the season concludes
        conf_p = paginate(aw["all_conference"], request.args.get("page", 1), per_page=6)
        cur_year = wd.display_base_year() + (wd.load_world()["year"] if wd.exists() else 0)
        past_years = [y for y in archive_years(division, gender) if y < cur_year]
        return render_template("awards.html", active="Awards", aw=aw, conf_p=conf_p,
                               coach_awards=coach_awards, u=u, uni_label=label, crest=crest,
                               final=final, phase=s["phase"], past_years=past_years,
                               week=s["current_week"], total_weeks=s["total_weeks"])

    @app.route("/awards/archive")
    def awards_archive_page():
        division, gender, label, u = _universe(request)
        years = archive_years(division, gender)
        year = request.args.get("year", type=int) or (years[0] if years else None)
        aw = awards_archive(division, gender, year) if year else None
        return render_template("awards_archive.html", active="Awards", u=u, uni_label=label,
                               crest=crest, years=years, year=year, aw=aw)

    @app.route("/hall-of-fame")
    def hall_of_fame():
        division, gender, label, u = _universe(request)
        import app.honors as honors
        uni_label = {(d, g): lbl for _v, d, g, lbl in UNIVERSES}
        # Individual singles/doubles champions come from the world_championship
        # snapshots (stored at each year rollover), keyed (year, division, gender).
        indiv: dict = {}
        for _v, d, g, _lbl in UNIVERSES:
            for e in past_individual_champions(d, g):
                indiv[(e["year"], d, g)] = e
        years = sorted(set(honors.years()) | {y for y, _d, _g in indiv}, reverse=True)
        archive = []
        for y in years:
            rows = honors.winners(y, ["national_champion", "national_poty", "national_coty"])
            unis: dict = {}
            for r in rows:
                slot = unis.setdefault((r["division"], r["gender"]), {})
                if r["award"] == "national_champion":
                    slot.setdefault("champion", r["school"])
                else:
                    slot[r["award"]] = r
            for (yy, d, g), e in indiv.items():
                if yy == y:
                    slot = unis.setdefault((d, g), {})
                    slot["singles"] = e.get("singles")
                    slot["doubles"] = e.get("doubles")
            archive.append({
                "year": y,
                "universes": [(uni_label.get(k, f"{k[0]} {k[1]}"), v)
                              for k, v in sorted(unis.items())],
            })
        return render_template("hall_of_fame.html", active="Hall of Fame",
                               archive=archive, u=u, uni_label=label, crest=crest)

    @app.route("/bracket")
    def bracket():
        division, gender, label, u = _universe(request)
        raw = request.args.get("size")          # no explicit size → division default (D1=96)
        try:
            size = int(raw) if raw else None
        except ValueError:
            size = None
        br = get_bracket(division, gender, size=size)
        return render_template("bracket.html", active="Bracket", br=br, u=u,
                               uni_label=label, division=division,
                               field=len(br.seeds) if br else 0, field_presets=FIELD_PRESETS)

    @app.route("/season/ita")
    def season_ita():
        # The Preseason NIT draws through the NCAA bracket's surface — same tree,
        # same canvas, same viewer — so it takes the same season picker too.
        division, gender, label, u = _universe(request)
        years = ita_bracket_years(division, gender)
        cur_year = wd.display_base_year() + (wd.load_world()["year"] if wd.exists() else 0)
        sel = request.args.get("year", type=int)
        view_year = sel if (sel and sel != cur_year) else None
        return render_template("ita.html", active="Season", u=u, uni_label=label,
                               br=ita_bracket_view(division, gender, year=view_year),
                               division=division, bracket_years=years,
                               cur_year=cur_year, sel_year=sel or cur_year)

    @app.route("/world-cups")
    def world_cups():
        # National-team cups: Davis Cup (men) / Billie Jean King Cup (women) —
        # derived off the same rosters as everything else, snapshotted at rollover.
        g = request.args.get("g", "men")
        if g not in ("men", "women"):
            g = "men"
        sel_year = request.args.get("year", type=int)
        cup = get_world_cup(g, year=sel_year)
        # ARCHIVED years only. The picker used to also offer the current year as soon
        # as the seasons completed, back when the cup was computed live at that point.
        # It is now an explicit step, so between "seasons complete" and "cup step run"
        # the current year has no cup — and `get_world_cup` falls through to the most
        # recent archive, which rendered LAST year's champion and draw under a pill
        # highlighting this year.
        years = sorted((wd.display_base_year() + y for y in wd.world_cup_years(DEFAULT_SEED)),
                       reverse=True)
        return render_template("world_cups.html", active="World Cups", g=g,
                               cup=cup, years=years, sel_year=sel_year, crest=crest)

    @app.route("/singles-championship")
    def singles_championship():
        division, gender, label, u = _universe(request)
        try:
            size = int(request.args.get("size", 128))
        except ValueError:
            size = 128
        years = championship_years(division, gender)
        sel = request.args.get("year", type=int)
        ch = get_singles_championship(division, gender, size=size, year=sel)
        return render_template("singles.html", active="Singles", u=u, uni_label=label,
                               division=division, ch=ch, champ_years=years,
                               sel_year=sel or (years[0] if years else None),
                               past_champs=past_individual_champions(division, gender),
                               field=len(ch.entries) if ch else 0, field_presets=[32, 64, 128])

    @app.route("/doubles-championship")
    def doubles_championship():
        division, gender, label, u = _universe(request)
        try:
            size = int(request.args.get("size", 64))
        except ValueError:
            size = 64
        years = championship_years(division, gender)
        sel = request.args.get("year", type=int)
        ch = get_doubles_championship(division, gender, size=size, year=sel)
        return render_template("doubles.html", active="Doubles", u=u, uni_label=label,
                               division=division, ch=ch, champ_years=years,
                               sel_year=sel or (years[0] if years else None),
                               past_champs=past_individual_champions(division, gender),
                               field=len(ch.entries) if ch else 0, field_presets=FIELD_PRESETS)

    @app.route("/projection")
    def projection():
        division, gender, label, u = _universe(request)
        sid = sm.get_or_create(division, gender, seed=wd.current_year_seed())
        return render_template("projection.html", active="Bracket", u=u, uni_label=label,
                               division=division, proj=sm.field_projection(sid))

    def _current_league():
        leagues = gs.list_leagues()
        if not leagues:
            return None, []
        lid = request.args.get("lg", type=int)
        chosen = next((l for l in leagues if l["id"] == lid), leagues[-1])
        return chosen, leagues

    @app.route("/gtt")
    def gtt_hub():
        league, leagues = _current_league()
        if not league:
            return render_template("gtt_hub.html", active="GTT", league=None, leagues=[])
        lid = league["id"]
        return render_template(
            "gtt_hub.html", active="GTT", league=league, leagues=leagues,
            can_next=gs.can_start_next(lid),
            standings=gs.standings(lid), honors=gs.honors_board(lid),
            history=gs.season_history(lid), transactions=gs.transactions(lid, limit=40),
            recent=gs.week_duals(lid, max(1, league["current_week"] - 1)),
            recent_week=max(1, league["current_week"] - 1))

    @app.route("/gtt/new", methods=["POST"])
    def gtt_new():
        # No seed input: a league always binds to the save's ACTIVE world (the
        # college game being played) — the pro league is a continuation of it,
        # never a self-contained parallel universe.
        name = (request.form.get("name") or "Global Team Tennis").strip()
        teams = min(16, max(4, request.form.get("teams", type=int) or gs.DEFAULT_TEAMS))
        lid = gs.create_league(name, n_teams=teams)
        return redirect(url_for("gtt_hub", lg=lid))

    @app.route("/gtt/advance", methods=["POST"])
    def gtt_advance():
        lid = request.form.get("lg", type=int)
        mode = request.form.get("mode", "step")
        if lid:
            if mode == "finish":
                gs.advance_all(lid, fidelity="fast")
            else:
                gs.advance(lid, fidelity="full")
        return redirect(url_for("gtt_hub", lg=lid))

    @app.route("/gtt/schedule")
    def gtt_schedule():
        league, _ = _current_league()
        if not league:
            return redirect(url_for("gtt_hub"))    # no league yet: the overview starts one
        return render_template("gtt_schedule.html", active="GTT Schedule", league=league,
                               sched=gs.season_schedule(league["id"]))

    @app.route("/gtt/leaders")
    def gtt_leaders():
        league, _ = _current_league()
        if not league:
            return redirect(url_for("gtt_hub"))    # no league yet: the overview starts one
        return render_template("gtt_leaders.html", active="GTT Leaders", league=league,
                               leaders=gs.league_leaders(league["id"]))

    @app.route("/gtt/draft")
    def gtt_draft():
        league, _ = _current_league()
        if not league:
            return redirect(url_for("gtt_hub"))    # no league yet: the overview starts one
        board = gs.draft_board(league["id"])
        return render_template("gtt_draft.html", active="GTT", league=league, board=board)

    @app.route("/gtt/delete", methods=["POST"])
    def gtt_delete():
        # Deleting a league is irreversible (rosters, results, honors, HoF all go);
        # the college world it drew graduates from is untouched.
        lid = request.form.get("lg", type=int)
        if lid:
            gs.delete_league(lid)
        return redirect(url_for("gtt_hub"))

    @app.route("/gtt/dual/<int:dual_id>")
    def gtt_dual(dual_id):
        league, _ = _current_league()
        if not league:
            return redirect(url_for("gtt_hub"))    # no league yet: the overview starts one
        detail = gs.dual_detail(league["id"], dual_id)
        if not detail:
            abort(404)
        import app.matchcenter as mc
        stat_groups = mc.stat_groups(mc.sum_gtt_lines(detail["lines"]))
        meetings = gs.prior_meetings(league["id"], detail["home_fid"], detail["away_fid"], dual_id)
        for m in meetings:
            m["url"] = url_for("gtt_dual", dual_id=m["id"], lg=league["id"])
        series = mc.summarize_series(meetings, detail["home_name"], detail["away_name"])
        return render_template("gtt_dual.html", active="GTT", league=league, d=detail,
                               stat_groups=stat_groups, meetings=meetings, series=series)

    @app.route("/gtt/franchise/<int:fid>")
    def gtt_franchise(fid):
        league, _ = _current_league()
        if not league:
            return redirect(url_for("gtt_hub"))    # no league yet: the overview starts one
        lid = league["id"]
        fr = next((f for f in gs.franchises(lid) if f["id"] == fid), None)
        if not fr:
            abort(404)
        row = next((r for r in gs.standings(lid) if r["fid"] == fid), None)
        return render_template("gtt_franchise.html", active="GTT", league=league,
                               fr=fr, row=row, roster=gs.franchise_roster(lid, fid),
                               free_agents=gs.free_agents(lid), franchises=gs.franchises(lid),
                               moves=[t for t in gs.transactions(lid) if t["fid"] == fid],
                               is_champion=(league.get("champion") == fid))

    @app.route("/gtt/franchise/<int:fid>/edit", methods=["POST"])
    def gtt_franchise_edit(fid):
        lid = request.form.get("lg", type=int)
        gs.edit_franchise(fid,
                          name=(request.form.get("name") or None),
                          city=(request.form.get("city") or None),
                          abbrev=(request.form.get("abbrev") or None))
        return redirect(url_for("gtt_franchise", fid=fid, lg=lid))

    @app.route("/gtt/franchise/<int:fid>/move", methods=["POST"])
    def gtt_move(fid):
        lid = request.form.get("lg", type=int)
        pid = request.form.get("pid", "")
        dest = request.form.get("dest", "")
        if lid and pid:
            dest_fid = None if dest in ("", "FA") else int(dest)
            gs.move_player(lid, pid, dest_fid)
        # land on whichever roster the player ended up on (or stay put for a waive)
        return redirect(url_for("gtt_franchise",
                                fid=(int(dest) if dest not in ("", "FA") else fid), lg=lid))

    @app.route("/gtt/alumni")
    def gtt_alumni():
        # Everyone who persisted past college, in one place — a query over the live
        # tables, deliberately not a separate archive that could drift from them.
        league, leagues = _current_league()
        state = request.args.get("state", "all")
        if state not in gs.ALUMNI_STATES:
            state = "all"
        people = gs.alumni(league["id"], state) if league else []
        counts = {}
        if league:
            for r in gs.alumni(league["id"], "all", limit=100000):
                counts[r["state"]] = counts.get(r["state"], 0) + 1
        return render_template("gtt_alumni.html", active="GTT", league=league,
                               leagues=leagues, people=people, state=state,
                               states=gs.ALUMNI_STATES, counts=counts)

    @app.route("/gtt/player/<pid>")
    def gtt_player(pid):
        league, _ = _current_league()
        if not league:
            return redirect(url_for("gtt_hub"))    # no league yet: the overview starts one
        detail = gs.player_detail(league["id"], pid)
        if not detail:
            abort(404)
        return render_template("gtt_player.html", active="GTT", league=league, p=detail)

    @app.route("/gtt/player/<pid>/enshrine", methods=["POST"])
    def gtt_enshrine(pid):
        lid = request.form.get("lg", type=int)
        if lid:
            gs.enshrine(lid, pid)
        return redirect(url_for("gtt_player", pid=pid, lg=lid))

    @app.route("/gtt/hall-of-fame")
    def gtt_hall():
        league, leagues = _current_league()
        if not league:
            return render_template("gtt_hall.html", active="GTT", league=None, leagues=[],
                                   hof=[], history=[])
        lid = league["id"]
        return render_template("gtt_hall.html", active="GTT", league=league, leagues=leagues,
                               hof=gs.hall_of_fame(lid), history=gs.season_history(lid))

    @app.route("/api/health")
    def health():
        # Liveness only — must NOT touch the world (see _prime_world). Always 200.
        return {"status": "ok"}, 200

    @app.route("/api/ready")
    def ready():
        # The loader polls this. Ready = no league yet (loader hands off to
        # onboarding) or the world is warm. Cheap + read-only; never primes.
        # A JHSAA-lab process (see `_jhsaa_lab_mode` below) deliberately never
        # builds a college roster cache at all (`skip_college=True`), so
        # `is_primed()`'s `bool(_roster_cache)` check can NEVER go true here —
        # the loader would poll forever and every page in lab mode would be
        # permanently stuck behind "Warming up the league…". There is no
        # college cache to wait for in this mode, so it's always ready.
        if os.environ.get("JHSAA_LAB_MODE"):
            return {"ready": True}, 200
        if not wd.exists():
            return {"ready": True}, 200
        # ‼️ The same "no college cache to wait for" case, reached WITHOUT the
        # env flag: a JHSAA-only save opened through the college launch. Keying
        # this answer on the flag alone left the loader polling forever on a
        # world that is simply not a college world. Report ready so the loader
        # stops and reloads — into `_prime_world`'s diagnostic, which explains
        # the wrong launch instead of spinning on it.
        if wd.is_jhsaa_only():
            return {"ready": True}, 200
        return {"ready": wd.is_primed()}, 200

    @app.route("/methodology")
    def methodology():
        return render_template("methodology.html", active="Methodology")

    @app.route("/guide")
    def guide():
        # The definitive, sectioned game manual — the same reference material as
        # docs/GUIDE.md (which is the canonical source: point an LLM sidecar at
        # that file for the full text plus the AAR changelog appendix). This page
        # is the in-app, player-facing rendering of it; keep the two in sync when
        # a system changes rather than letting one drift stale.
        from .guide_data import APPENDIX_CATEGORIES
        return render_template("guide.html", active="Guide",
                               appendix_cats=APPENDIX_CATEGORIES,
                               scale_rows=_str_scale_rows())

    def _dual_pick(req):
        """Resolve (gender, home_div, away_div, home_schools, away_schools, home, away)
        for the exhibition dual. Gender is shared; each side picks its OWN division so
        talent can be benchmarked across levels. Falls back cleanly when a school isn't
        in the (possibly just-switched) division on its side."""
        divisions = list(dict.fromkeys(d for _v, d, _g, _l in UNIVERSES))   # D1..D4, in order
        gender = req.args.get("gender", "men")
        if gender not in ("men", "women"):
            gender = "men"
        home_div = req.args.get("home_div", "D1")
        away_div = req.args.get("away_div", "D1")
        if home_div not in divisions:
            home_div = divisions[0]
        if away_div not in divisions:
            away_div = divisions[0]
        home_schools = programs_for(home_div, gender)
        away_schools = programs_for(away_div, gender)
        home = req.args.get("home")
        if home not in home_schools:
            home = "Oregon" if "Oregon" in home_schools else home_schools[0]
        away = req.args.get("away")
        if away not in away_schools:
            away = "Stanford" if "Stanford" in away_schools else away_schools[0]
        return (gender, divisions, home_div, away_div,
                home_schools, away_schools, home, away)

    @app.route("/dual")
    def dual():
        (gender, divisions, home_div, away_div,
         home_schools, away_schools, home, away) = _dual_pick(request)
        home_ranks = {r.school: r for r in ranking_rows(home_div, gender)}
        away_ranks = {r.school: r for r in ranking_rows(away_div, gender)}
        return render_template("dual_setup.html", active="Dual Simulator",
                               home_schools=home_schools, away_schools=away_schools,
                               home=home, away=away, crest=crest,
                               home_ranks=home_ranks, away_ranks=away_ranks,
                               fidelities=FIDELITIES, gender=gender, divisions=divisions,
                               home_div=home_div, away_div=away_div)

    @app.route("/dual/run")
    def dual_run():
        (gender, divisions, home_div, away_div,
         home_schools, away_schools, home, away) = _dual_pick(request)
        if home_div == away_div and home == away:
            away = next((s for s in away_schools if s != home), away)
        try:
            seed = int(request.args.get("seed", "7"))
        except ValueError:
            seed = 7
        fidelity = request.args.get("fidelity", "full")
        if fidelity not in FIDELITIES:
            fidelity = "full"
        view = run_dual_view(home_div, away_div, gender, home, away,
                             seed=seed, fidelity=fidelity)
        return render_template("dual_result.html", active="Dual Simulator", v=view,
                               home=home, away=away, gender=gender,
                               home_div=home_div, away_div=away_div)

    @app.route("/teams")
    def teams():
        division, gender, label, u = _universe(request)
        school = request.args.get("school")
        if not school:
            conf = request.args.get("conf", "All")
            groups = teams_by_conference(division, gender, conf)
            p = paginate(groups, request.args.get("page", 1), per_page=8)
            return render_template("teams_index.html", active="Teams", u=u, uni_label=label,
                                   groups=p.items, p=p,
                                   conferences=conferences_for(division, gender), conf=conf)
        rows = team_roster(division, gender, school)
        live = ranking_rows(division, gender)
        if not rows:
            school = live[0].school
            rows = team_roster(division, gender, school)
        power6 = next((r.p6 for r in live if r.school == school), 0.0)
        abbr, color = crest(school)
        # The LIVE row. This used to be `rankings_data.get_row`, which reads the
        # design prototype's hard-coded sample table: any school that table named
        # showed the prototype's Power Index (Michigan 0.7765) while Rankings and
        # the Season Hub showed the real one (0.8403), and every other school
        # showed none at all.
        row = next((r for r in live if r.school == school), None)
        if row is not None and not row.pi:
            row = None                              # unplayed: no index to show yet
        div_obj = load_division(division, gender)
        prog = div_obj.by_school(school)
        conf = team_conference(division, gender, school) or (row.conf if row else "")
        conf_abbr = (prog.conf_abbr if prog else "") or conf
        # Team picker: a separate CONFERENCE filter + ALPHABETICAL schools, so a team is easy to
        # find (the old picker listed every school in ranking order).
        _progs = {p.school: p for p in div_obj.programs}
        _sch_conf = {r.school: getattr(_progs.get(r.school), "conf_abbr", "") for r in live}
        conferences = sorted({c for c in _sch_conf.values() if c})
        conf_filter = request.args.get("conf", "All")
        if conf_filter != "All" and conf_filter not in conferences:
            conf_filter = "All"
        schools = sorted(r.school for r in live
                         if conf_filter == "All" or _sch_conf.get(r.school) == conf_filter)
        if school not in schools:                       # keep the current team selectable
            schools = sorted(set(schools) | {school})
        return render_template("teams.html", active="Teams", rows=rows, school=school,
                               abbr=abbr, color=color, row=row, power6=power6, conf=conf,
                               conf_abbr=conf_abbr, schools=schools, conferences=conferences,
                               conf_filter=conf_filter, u=u,
                               uni_label=label, staff=coaching_staff(division, gender, school),
                               results=team_results(division, gender, school), crest=crest,
                               city=(prog.location if prog else ""),
                               budget=team_budget(division, gender, school),
                               injuries=injury_rows(division, gender, school),
                               history=program_history(division, gender, school))

    @app.route("/injuries")
    def injuries_page():
        division, gender, label, u = _universe(request)
        conf = request.args.get("conf", "All")
        status = request.args.get("status", "active")        # who's hurt now, by default
        rows = injury_rows(division, gender, conf_filter=conf,
                           active_only=(status != "all"))
        rows.sort(key=lambda r: (r["school"], not r["active"]))
        return render_template("injuries.html", active="Injuries", u=u, uni_label=label,
                               rows=rows, conf=conf, status=status,
                               conferences=conferences_for(division, gender))

    @app.route("/player/<pid>")
    def player(pid):
        division, gender, label, u = _universe(request)
        sid = sm.get_or_create(division, gender, seed=wd.current_year_seed())
        info = sm.player_info(sid, pid)
        is_alumni = False
        if not info:
            # Maybe it's a free-agent pro not yet on any roster — render a preview (STR +
            # attributes) so they can be scouted BEFORE being signed through the portal.
            found = wd.find_pro(DEFAULT_SEED, pid)
            if found:
                from app.web.state import scout_bars as _sb
                from app import pros as _pros
                pro, pg, _cyc, _dest = found
                info = {"name": pro.name, "school": _dest or "Pros", "class": "Pro",
                        "country": pro.country, "secondary_country": getattr(pro, "secondary_country", ""),
                        "hometown": getattr(pro, "hometown", ""), "major": "",
                        "overall": pro.current_overall(), "ceiling": pro.ceiling_overall(),
                        "walk_on": False, "high_school": "", "school_city": "",
                        "recruit_stars": 6, "is_pro": True, "free_agent": not _dest,
                        "signed_with": _dest, "scholarship": 0.0, "scholarship_label": ""}
                _empty_box = {"any": False, "lines": [], "rows": [], "tcells": {},
                              "toverall": "", "tdual": ""}
                return render_template("player.html", active="", pid=pid, info=info,
                                       career=[], career_table=[],
                                       records={"singles": _empty_box, "doubles": _empty_box},
                                       strv=round(pro.str_value(), 1), rel=0.0, wins=0, losses=0,
                                       gender=pg, honor_years=[], ranks=[], journey=[],
                                       attrs=_sb(pro), crest=crest, u=u,
                                       uni_label="Pro free agent")
            # Alumni / historical fallback: graduates and moved players persist in the
            # world store (world_signing / world_roster keeps every year) even after
            # they leave the current season's rosters — hydrate from there so archive
            # links (Hall of Fame, past singles/doubles champions, old honors) never
            # 404. The career card below reads persisted history + honors, so it
            # renders their full record; only live-season bits come back empty.
            from app import economy
            p = wd.find_persisted_player(pid)
            if not p:
                abort(404)
            school, _pdiv = wd.persisted_team(pid)
            # A persisted roster row can also be a current player viewed from the
            # wrong universe. Only the graduate archive enables coach conversion.
            is_alumni = wd.is_graduate(pid)
            info = {"name": p.name, "school": school or "—",
                    "class": getattr(p, "class_year", ""),
                    "country": getattr(p, "country", ""),
                    "secondary_country": getattr(p, "secondary_country", ""),
                    "hometown": getattr(p, "hometown", ""),
                    "major": getattr(p, "major", ""),
                    "overall": p.current_overall(), "ceiling": p.ceiling_overall(),
                    "walk_on": getattr(p, "walk_on", False),
                    "high_school": getattr(p, "high_school", ""), "school_city": "",
                    "recruit_stars": getattr(p, "recruit_stars", 0),
                    "recruit_tier": getattr(p, "recruit_tier", ""),
                    "scholarship": getattr(p, "scholarship", 0.0),
                    "scholarship_label": economy.fraction_label(
                        getattr(p, "scholarship", 0.0))}
        strv, rel = sm.season_player_str(sid).get(pid, (None, 0.0))
        from app.ncaa import player_by_pid
        from app.web.state import scout_bars
        from app import pros as _pros
        pr = player_by_pid(pid)
        # Pros live in world_roster (portal-injected), not the base index — resolve from
        # the persisted roster so the green PRO badge shows on their page. The same
        # fallback serves alumni (graduated / moved players reached from the archives).
        _pp = pr or wd.find_persisted_player(pid)
        attrs = scout_bars(_pp) if _pp else []
        info["is_pro"] = _pros.is_pro(_pp) if _pp else False
        career, (wins, losses) = player_career(division, gender, pid)
        career_table = player_career_table(division, gender, pid)
        records = player_career_records(division, gender, pid)
        honor_years = player_career_honors(division, gender, pid)
        ranks = player_ranks(division, gender, pid)
        journey = player_journey(division, gender, pid)
        season_stats = sm.player_season_stats(sid).get(pid)
        intl = wd.player_world_cups(DEFAULT_SEED, pid)   # International record (cups)
        import app.coachreg as coachreg
        linked_coach = coachreg.coach_for_player(pid)
        return render_template("player.html", active="Teams", pid=pid, info=info,
                               career=career, career_table=career_table, records=records,
                               strv=strv, rel=rel, wins=wins, losses=losses, gender=gender,
                               honor_years=honor_years, ranks=ranks, journey=journey,
                               season_stats=season_stats, intl=intl,
                               linked_coach=linked_coach, is_alumni=is_alumni,
                               coach_move_tree=coach_move_tree() if is_alumni and not linked_coach else {},
                               attrs=attrs, crest=crest, u=u, uni_label=label)

    @app.route("/player/<pid>/become-coach", methods=["POST"])
    def player_become_coach(pid):
        """Give an alumnus a new coaching identity at the program the user picks."""
        division, gender, _label, u = _universe(request)
        p = wd.find_persisted_player(pid)
        if not p or not wd.is_graduate(pid):
            abort(404)
        import app.coachreg as coachreg
        from app import coachgen
        role = request.form.get("role", "asst")
        if role not in ("head", "assoc", "asst"):
            role = "asst"
        dest = request.form.get("dest_school", "")
        try:
            pdiv, coach_gender, school = dest.split("|", 2)
        except ValueError:
            abort(400)
        if coach_gender not in ("men", "women") or pdiv not in ("D1", "D2", "D3", "D4"):
            abort(400)
        # Never trust the form's program tuple: it must resolve in that universe.
        if load_division(pdiv, coach_gender).by_school(school) is None:
            abort(400)
        coachgen.ensure(pdiv, coach_gender, school, role)
        overall = float(p.current_overall())
        c = coachreg.create_from_player(
            pid, name=p.name, home_country=getattr(p, "country", "US"),
            division=pdiv, gender=coach_gender, school=school, role=role,
            dev=max(25, min(80, overall + 4)), rec=max(25, min(80, overall - 3)),
            tac=max(25, min(80, overall)))
        reset_all()
        return redirect(url_for("coach", coach_id=c["coach_id"], u=u))

    @app.route("/ncaa")
    def ncaa_bracket():
        division, gender, label, u = _universe(request)
        years = ncaa_bracket_years(division, gender)
        cur_year = wd.display_base_year() + (wd.load_world()["year"] if wd.exists() else 0)
        sel = request.args.get("year", type=int)
        view_year = sel if (sel and sel != cur_year) else None
        return render_template("ncaa_bracket.html", active="NCAA Bracket", u=u, uni_label=label,
                               br=ncaa_bracket_view(division, gender, year=view_year),
                               division=division, bracket_years=years,
                               cur_year=cur_year, sel_year=sel or cur_year)

    @app.route("/results")
    def results():
        division, gender, label, u = _universe(request)
        wk = request.args.get("week")
        res = results_by_week(division, gender, week=wk)
        return render_template("results.html", active="Results", u=u, uni_label=label, res=res)

    # ------------------------------------- the density pass, college side --------
    # Owner, 2026-12: "same for the college game, it's the same sim". The college
    # counterparts of the JHSAA cards, search palette and desk; same templates'
    # look, same script (static/js/game_ui.js), the college's own data.

    def _college_trend(seasons: list, n: int = 6) -> list[dict]:
        """`program_history` rows (newest first) as the graphics' trend points,
        oldest first: a conference title stands where a district title does, an
        NCAA bid where State does, a national title where a State title does."""
        out = []
        for r in reversed(seasons[:n]):
            w_, l_ = r.get("wins") or 0, r.get("losses") or 0
            out.append({"played": True, "season_year": None, "year": r.get("year"),
                        "record": f"{w_}-{l_}", "pct": (w_ / (w_ + l_)) if (w_ + l_) else 0.0,
                        "finish": r.get("ncaa") or "",
                        "district_title": bool(r.get("reg_conf_champ") or r.get("ct_champ")),
                        "made_state": bool(r.get("ncaa")),
                        "champion": bool(r.get("national_champ"))})
        return out

    @app.route("/card/team")
    def card_team():
        division, gender, label, u = _universe(request)
        school = request.args.get("school", "")
        _w = wd.load_world(DEFAULT_SEED) if wd.exists() else None
        stamp = (_w["id"], _w["year"], _w["week"]) if _w else (0, 0, 0)
        rows_by = _jh_card_cached(("crank", division, gender, stamp),
                                  lambda: {r.school: r for r in ranking_rows(division, gender)})
        row = rows_by.get(school)
        if row is None:
            abort(404)

        def build():
            hist = program_history(division, gender, school)
            res = team_results(division, gender, school)
            return {"row": row, "trend": _college_trend(hist["seasons"]),
                    "results": ["W" if d["won"] else "L" for d in res["results"]],
                    "honors": hist["honors"]}
        card = _jh_card_cached(("cteam", u, school, stamp), build)
        abbr, color = crest(school)
        return render_template("_card_college.html", kind="team", c=card, school=school,
                               abbr=abbr, color=color, u=u, uni_label=label)

    @app.route("/card/player/<pid>")
    def card_player(pid):
        division, gender, label, u = _universe(request)
        sid = sm.get_or_create(division, gender, seed=wd.current_year_seed())
        info = sm.player_info(sid, pid)
        if not info:
            p = wd.find_persisted_player(pid)
            if p is None:
                abort(404)
            school, _pdiv = wd.persisted_team(pid)
            info = {"name": p.name, "school": school or "", "class": getattr(p, "class_year", "")}

        def build():
            table = player_career_table(division, gender, pid)
            return {"table": table, "honors": player_career_honors(division, gender, pid)}
        _w = wd.load_world(DEFAULT_SEED) if wd.exists() else None
        card = _jh_card_cached(("cplayer", u, pid, (_w["id"], _w["year"], _w["week"])
                                if _w else (0, 0, 0)), build)
        seasons = [{"grade": r.get("class") or "", "wins": r.get("w") or 0, "losses": r.get("l") or 0,
                    "record": f"{r.get('w') or 0}-{r.get('l') or 0}", "school": r.get("school")}
                   for r in (card["table"] or []) if not r.get("live") or (r.get("w") or r.get("l"))]
        w_ = sum(x["wins"] for x in seasons)
        l_ = sum(x["losses"] for x in seasons)
        return render_template("_card_college.html", kind="player", info=info, pid=pid,
                               seasons=seasons, record=f"{w_}-{l_}", honors=card["honors"],
                               u=u, uni_label=label)

    @app.route("/card/coach/<coach_id>")
    def card_coach(coach_id):
        division, gender, label, u = _universe(request)
        c = get_coach(coach_id)
        if not c:
            abort(404)
        _w = wd.load_world(DEFAULT_SEED) if wd.exists() else None
        career = _jh_card_cached(("ccoach", coach_id, (_w["id"], _w["year"], _w["week"]) if _w else 0),
                                 lambda: coach_career_table(coach_id))
        return render_template("_card_college.html", kind="coach", c=c, career=career,
                               coach_id=coach_id, u=u, uni_label=label)

    @app.route("/palette")
    def palette():
        """Cmd+K for the college game: programs in the universe on screen, players
        by name (the same search the top bar runs) and coaches."""
        division, gender, label, u = _universe(request)
        q = (request.args.get("q") or "").strip()
        ql = q.lower()
        if len(q) < 2:
            return jsonify({"items": []})
        items = []
        # The name lists are built once per universe per week and reused for
        # every keystroke (density pass: a search must answer as you type).
        _w = wd.load_world(DEFAULT_SEED) if wd.exists() else None
        stamp = (_w["id"], _w["year"], _w["week"]) if _w else (0, 0, 0)
        progs = _jh_card_cached(("cprogs", division, gender, stamp), lambda: [
            (r.school, r.conf_abbr or "", r.rec) for r in ranking_rows(division, gender)])
        for school_, conf_, rec_ in progs:
            if ql in school_.lower() or ql == conf_.lower():
                items.append({"kind": "Program", "label": school_, "sub": f"{conf_} · {rec_}",
                              "url": url_for("teams", school=school_, u=u)})
        # Players: this universe's pid index only — the same index the top bar's
        # search reads, without its walk over every universe and the recruiting
        # class (minutes cold; a keystroke must never pay that).
        try:
            n = 0
            names = _jh_card_cached(("cnames", division, gender, stamp), lambda: [
                (pid, info["name"], info.get("school") or "", info.get("class") or "")
                for pid, info in sm._pid_index(division, gender).items()])
            for pid, name, school_, cls_ in names:
                if ql in name.lower():
                    items.append({"kind": "Player", "label": name,
                                  "sub": " · ".join(x for x in (school_, cls_) if x),
                                  "url": url_for("player", pid=pid, u=u)})
                    n += 1
                    if n >= 25:
                        break
        except Exception:
            logging.getLogger(__name__).exception("palette player search")
        # Head coaches: one indexed read of the seat table, names cached.
        try:
            import app.coachreg as coachreg
            heads = _jh_card_cached(("cheads", division, gender, stamp), lambda: [
                (cid, (coachreg.get(cid) or {}).get("name", ""), school_)
                for school_, cid in coachreg.head_seats(division, gender).items()])
            for cid, name, school_ in heads:
                if ql in name.lower():
                    items.append({"kind": "Coach", "label": name, "sub": f"Head coach · {school_}",
                                  "url": url_for("coach", coach_id=cid, u=u)})
        except Exception:
            logging.getLogger(__name__).exception("palette coach search")
        items.sort(key=lambda it: (not it["label"].lower().startswith(ql), it["kind"], it["label"]))
        return jsonify({"items": items[:30]})

    @app.route("/desk")
    def desk():
        """The college DESK — the JHSAA desk's counterpart (owner, 2026-12): the
        coaching moves and the misplaced players, each with its action in the row.
        The shell paints at once; each panel loads on its own (`desk_panel`),
        because the coaching market reads every staff in the gender and costs
        the same ~50s cold that the Staff search page does."""
        division, gender, label, u = _universe(request)
        div_f = request.args.get("div", division)
        return render_template("desk.html", active="Desk", u=u, uni_label=label,
                               gender=gender, division=division, div_f=div_f)

    @app.route("/desk/panel/<which>")
    def desk_panel(which):
        """One desk panel as a FRAGMENT; 202 while it builds (the panel polls).
        Writes go through the existing coach routes and the editor's batch move."""
        division, gender, label, u = _universe(request)
        div_f = request.args.get("div", division)
        next_url = request.args.get("next") or url_for("desk", u=u, div=div_f)
        if not next_url.startswith("/desk"):
            next_url = url_for("desk", u=u, div=div_f)
        if which == "coaching":
            def build():
                heads = staff_search(gender, division=div_f, role="head", sort="tenure", q="")
                asst = staff_search(gender, division=div_f, role="assistant", sort="overall", q="")
                ready = [r for r in asst["rows"] if r.get("hc_ready")][:40]
                long_tenure = sorted(heads["rows"], key=lambda r: -(r.get("tenure") or 0))[:40]
                hist = {}
                for r in long_tenure:
                    key = (r["division"], r["gender"], r["school"])
                    if key not in hist:
                        hist[key] = _college_trend(program_history(*key)["seasons"], 5)
                    r["trend"] = hist[key]
                return long_tenure, ready
            key = ("cdesk", gender, div_f)
            job = _jh_deferred(key, build, wait=1.0)
            if job is None:
                return Response('<p class="jh-desk-wait" data-desk-retry>Reading every coaching '
                                'staff. This panel fills itself in.</p>', status=202)
            _jh_job_pop(key)
            if job["error"]:
                return Response(f'<p class="jh-desk-wait">{_html_escape(job["error"])}</p>', status=500)
            heads, ready = job["result"]
            # One program list per division (owner review 2026-12): `coach_move`
            # reads a bare school name as the coach's OWN division, so offering
            # another division's programs moved assistants into a seat created
            # in the wrong division. Each row picks from its own division only.
            from app.ncaa import load_division as _load_div
            progs = {d: sorted(p.school for p in _load_div(d, gender).programs)
                     for d in sorted({r["division"] for r in ready})}
            return render_template("_desk_coaching.html", heads=heads, ready=ready, u=u,
                                   next_url=next_url, crest=crest, programs_by_div=progs)
        if which == "moves":
            import app.scout_intel as si
            key = ("cdesk-moves", gender)
            job = _jh_deferred(key, lambda: si.underplaced_board(
                gender, division="All", class_year="All", sort="gap", q="")[:60], wait=1.0)
            if job is None:
                return Response('<p class="jh-desk-wait" data-desk-retry>Building the board. '
                                'This panel fills itself in.</p>', status=202)
            _jh_job_pop(key)
            if job["error"]:
                return Response(f'<p class="jh-desk-wait">{_html_escape(job["error"])}</p>', status=500)
            under = job["result"]
            return render_template("_desk_moves.html", under=under, u=u, next_url=next_url,
                                   programs=sorted({s_ for _l, sl in all_programs_grouped(gender) for s_ in sl}))
        abort(404)

    @app.route("/search")
    def search():
        division, gender, label, u = _universe(request)
        q = request.args.get("q", "")
        res = search_players(q)
        return render_template("search.html", active="", u=u, uni_label=label, res=res, q=q)

    @app.route("/transfers")
    def transfers():
        division, gender, label, u = _universe(request)
        year = request.args.get("year", type=int)
        tp = transfer_portal_view(division, gender, year=year)
        from .pagination import per_page_arg
        pg = paginate(tp["transfers"], request.args.get("page", 1),
                      per_page=per_page_arg(request.args.get("per"), 40))
        return render_template("transfers.html", active="Transfer Portal", u=u, uni_label=label,
                               tp=tp, p=pg, sel_year=year)

    @app.route("/recruiting")
    def recruiting():
        division, gender, label, u = _universe(request)
        rg = RECRUIT_GENDERS.get(gender, "male")
        grad_year = wd.recruiting_grad_year()   # the single active class — this year only
        scope = request.args.get("scope", "national")
        state = request.args.get("state", "California")
        status = request.args.get("status", "all")
        rows = recruit_rows(rg, grad_year, scope=scope, state=state, division=division,
                            unsigned_only=(status == "unsigned"))
        p = paginate(rows, request.args.get("page", 1))
        return render_template("recruiting.html", active="Recruiting", rows=p.items, p=p,
                               total=len(rows), gender=gender, grad_year=grad_year,
                               scope=scope, state=state, status=status, u=u, uni_label=label,
                               states=[s for s, _ in US_STATES],
                               grad_years=[grad_year])

    @app.route("/recruit/<pid>")
    def recruit(pid):
        division, gender, label, u = _universe(request)
        rg = RECRUIT_GENDERS.get(gender, "male")
        grad_year = wd.recruiting_grad_year()   # the single active class — this year only
        p = get_recruit(rg, grad_year, pid, division=division)
        if p is None:
            abort(404)
        view = recruit_profile(p, division, gender, grad_year)
        # A Jefferson recruit came out of the JHSAA, so their four high-school seasons
        # can be replayed on demand (deterministic; a roster build per year, no duals).
        hs = []
        if getattr(p, "jhsaa", None):
            try:
                from app import jhsaa as _jh
                hs = _jh.career(p.jhsaa["school"], gender, p.name, grad_year,
                                salt=wd.active_salt())
            except Exception:
                hs = []
        # The junior match record is its own view, fifty matches a page.
        mp = paginate(getattr(p, "junior_matches", None) or [], request.args.get("page", 1))
        return render_template("recruit.html", active="Recruiting", p=p, view=view, hs=hs, mp=mp,
                               gender=gender, grad_year=grad_year, u=u, uni_label=label)

    # ---- JHSAA: state → classification → district → school → player -----------
    # Another layer of the same world, so it browses like the college one. Every
    # route carries the SAME scope in the query string (`g` gender, `group`
    # classification, `year` season), which is what keeps a selected class selected
    # as you move down and back up. All of them READ the archive the rung wrote at
    # week 0 — a JHSAA season is ~5,100 duals and is never re-simulated on a request.

    def _jh_scope_args():
        """The scope every JHSAA page is browsed in, off the query string."""
        division, gender, label, u = _universe(request)
        g = request.args.get("g") or ("girls" if gender in ("women", "female") else "boys")
        year = request.args.get("year", type=int)
        return gender, label, u, g, request.args.get("group"), year

    # ---- the scope bar is STICKY (owner rule 2026-08) ------------------------
    # Changing gender, class or season must keep you on the surface you are ON,
    # swapped for that scope — the bar used to send every page back to the state
    # hub, so comparing the boys' and girls' rankings meant hub → rankings again.
    #
    # Two tables, because "stay here" is not always meaningful. A class switch on a
    # page keyed to ONE program (a school, a player) has nowhere to stay, so it
    # lands on the nearest page that IS about a class. A class-BLIND page (the TOC,
    # the history board) is different and stays put: the class it carries is only
    # the scope bar's memory, so switching there keeps your place for the way out.
    _JH_CLASS_FALLBACK = {"jhsaa_school": "jhsaa_page", "jhsaa_player": "jhsaa_page",
                          "jhsaa_transfers": "jhsaa_page",
                          "jhsaa_lineup_lab_route": "jhsaa_page",
                          # a league is (classification, name): the same league name
                          # in another class is a DIFFERENT league, so a class switch
                          # goes to that class's league index, never to a same-named
                          # league that may not exist.
                          "jhsaa_district": "jhsaa_districts",
                          # Same rule for a district's JV qualifier: it is keyed
                          # (classification, name) too, so the same league name in
                          # another class is a different league — and may not exist.
                          "jhsaa_district_jv": "jhsaa_districts"}
    # A pid is a seat on ONE gender's roster, so it cannot follow a gender switch;
    # the same school's other program can.
    _JH_GENDER_FALLBACK = {"jhsaa_player": "jhsaa_school",
                           # a coach holds a seat on ONE gender's staff; the other
                           # gender's coaches are the directory's to list
                           "jhsaa_coach": "jhsaa_coaches"}
    #: Path arguments that identify WHICH page this is — carried through a scope
    #: change, dropped when the change falls back to another endpoint.
    _JH_PATH_ARGS = {"jhsaa_district": ("group", "district"),
                     # ‼️ WITHOUT THIS THE SCOPE BAR CANNOT REBUILD THE PAGE'S OWN
                     # URL. `jh_scope_url` re-emits `request.endpoint`, so an
                     # endpoint whose path carries an identifier must name it here
                     # or `url_for` raises BuildError on every scope control — a
                     # 500 on the whole page, from the header, for a route that is
                     # otherwise correct.
                     "jhsaa_district_jv": ("group", "district"),
                     "jhsaa_school": ("school", "year"),
                     "jhsaa_player": ("school", "pid"),
                     "jhsaa_coach": ("coach_id",)}

    def jh_scope_url(scope, u, **change):
        """This page, with ONE scope axis changed. `change` is `g=`, `group=` or
        `year=` — whichever control the reader just used."""
        ep = request.endpoint or "jhsaa_page"
        if not ep.startswith("jhsaa"):
            ep = "jhsaa_page"
        # ‼️ THE REQUEST'S OWN ARGS COME FIRST, and `group` is why. The Players and
        # Mismatches directories run on `group=All`, which `jhsaa_scope_view`
        # normalises to the first classification for the RAIL (there is no "All" tab
        # to light up) — so seeding `args` from the scope and filling in the request
        # afterwards silently rewrote All → 9A, and a gender switch narrowed the
        # directory to one class while looking like it changed nothing but gender.
        # The page's other query state (a sort, a district select, a filter mode)
        # rides along for the same reason: switching gender must not re-sort the
        # table you were reading.
        args = {k: v for k, v in request.args.items()
                # `page` is a position in a list the change is about to re-make, and
                # `gender` is those directories' OWN gender filter — kept, it would
                # silently outrank the gender the reader just picked up here.
                if not (k == "page" or (k == "gender" and "g" in change)
                        # The program directory's class grouping shows the class the
                        # rail names, so a class picked there replaces "all".
                        or (k == "sec" and "group" in change
                            and request.args.get("mode") == "class"))}
        for k in _JH_PATH_ARGS.get(ep, ()):
            v = (request.view_args or {}).get(k)
            if v is not None:
                args[k] = v
        args.setdefault("u", u)
        args.setdefault("g", scope["gender"])
        args.setdefault("group", scope["group"])
        # ⚠️ `year` is the one axis the SCOPE owns rather than the request: `pin` is
        # the year a link must CARRY (None on the latest season, so URLs stay clean
        # and follow the world forward), and a stale `year=` in the query would
        # outlive the season it named.
        args["year"] = scope["pin"]
        args.update(change)
        fallback = (_JH_CLASS_FALLBACK.get(ep) if "group" in change else
                    _JH_GENDER_FALLBACK.get(ep) if "g" in change else None)
        if fallback:
            keep = {"school"} if fallback == "jhsaa_school" else set()
            args = {k: v for k, v in args.items()
                    if k in {"u", "g", "group", "year"} | keep}
            ep = fallback
        return url_for(ep, **{k: v for k, v in args.items() if v is not None})

    app.jinja_env.globals["jh_scope_url"] = jh_scope_url

    def jh_here(**change):
        """This page with some of ITS OWN query args changed — a sort, a filter,
        a view. An empty value removes the arg, and `page` always resets: it is a
        position in a list the change is about to re-make."""
        from urllib.parse import urlencode
        args = request.args.to_dict()
        args.pop("page", None)
        for k, v in change.items():
            if v in (None, ""):
                args.pop(k, None)
            else:
                args[k] = v
        return request.path + ("?" + urlencode(args) if args else "")

    app.jinja_env.globals["jh_here"] = jh_here
    # ‼️ WHICH CLASSES USE THE AT-LARGE COMMITTEE IS DERIVED, NEVER TYPED INTO A
    # TEMPLATE. The committee's empty state and the sub-rail tooltip each carried
    # their own hand-written list ("7A, 8A, 9A and Group 1", "the 48-team
    # groups"), so after the 2026-09 expansion a reader browsing a 6A archive was
    # told their class never uses the committee at all. `jhsaa.parastate_blurb`
    # reads `AT_LARGE_BIDS`/`STATE_FIELD`, so the copy moves with the tables.
    from app.jhsaa import parastate_blurb as _jh_parastate_blurb
    app.jinja_env.globals["jh_parastate_blurb"] = _jh_parastate_blurb
    # A tight-space display form for a classification — "Group 1" -> "G1" — for
    # narrow table columns and chips. Never the stored identity; see jhsaa.group_short.
    from app.jhsaa import group_short as _jh_group_short
    app.jinja_env.filters["jh_group_short"] = _jh_group_short

    @app.route("/jhsaa/schools")
    def jhsaa_schools():
        """The program directory — every school in the association, grouped by county
        or by classification and league, with a filter box over the lot.

        There was no way to see all the programs: the only full list was the Rankings
        page, one class at a time and ordered on TOSS, so finding a program by town or
        league meant ctrl-F. Modelled on the OSAA's two schools pages."""
        gender, label, u, g, group, year = _jh_scope_args()
        view = jhsaa_schools_view(DEFAULT_SEED, g, mode=request.args.get("mode", ""),
                                  group=group, year=year)
        # Each program's latest season and last six (density pass, 2026-12): a
        # directory of names told you nothing about who was good. One query.
        trends, latest = {}, {}
        w = wd.load_world(DEFAULT_SEED)
        if w:
            ys = list(reversed(wd.jhsaa_years(w["id"], g)[:6]))
            if ys:
                rows = wd.jhsaa_rows_for_years(w["id"], g, ys)
                for name, by_year in rows.items():
                    trends[name] = _jh_trend(by_year, ys)
                    latest[name] = by_year.get(ys[-1])
        return render_template("jhsaa_schools.html", active="High School", view=view,
                               trends=trends, latest=latest,
                               trend_n=len(next(iter(trends.values()), [])) or 1,
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/titles")
    def jhsaa_titles():
        """The title board — every program against every thing there is to win: the
        TOC, each State finish, and each round of the road to State.

        Under History beside the champions grid (owner, 2026-08), because it answers
        the other half of that question: the grid is "who won 9A in 2035", this is
        "what has this program ever won"."""
        gender, label, u, g, group, year = _jh_scope_args()
        view = jhsaa_titles_view(DEFAULT_SEED, g, group, year)
        return render_template("jhsaa_titles.html", active="High School", view=view,
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/repeat-poy")
    def jhsaa_repeat_poy_view():
        """Repeat Players of the Year — a CAREER list, on the History sub-rail
        (owner request, 2026-08).

        Class POY only, every player with two or more, uncapped and scrolling. It
        is class-BLIND like the Title Board: a career crosses reclassification and
        play-up, so the classification rides on each award instead of filtering the
        page. `group` is carried for the scope bar's memory alone."""
        gender, label, u, g, group, _year = _jh_scope_args()
        view = jhsaa_repeat_poy(DEFAULT_SEED, g, group)
        return render_template("jhsaa_repeat_poy.html", active="High School",
                               view=view, gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/alumni")
    def jhsaa_alumni():
        """The Jefferson alumni tracker (owner rule 2026-11): where each
        graduating class played college tennis, as a paged, searchable list — one
        class (the season in the scope bar), every class, by college or by high
        school. Every filter is a query arg, so the scope bar carries them."""
        gender, label, u, g, group, year = _jh_scope_args()
        a = request.args
        view = jhsaa_alumni_view(
            DEFAULT_SEED, g, group, year, mode=a.get("mode", "class"),
            division=a.get("div", ""), status=a.get("status", ""), q=a.get("q", ""),
            sort=a.get("sort", ""), direction=a.get("dir", ""),
            page=a.get("page", 1, type=int) or 1, college=a.get("college", ""),
            hs=a.get("hs", ""))
        return render_template("jhsaa_alumni.html", active="High School",
                               view=view, gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/coach-records")
    def jhsaa_coach_records():
        """Coach records — most head-coach dual wins and multiple state titles,
        this sport or both (owner, 2026-09). History sub-rail."""
        from app.web.state import jhsaa_coach_records_view
        gender, label, u, g, group, _year = _jh_scope_args()
        view = jhsaa_coach_records_view(DEFAULT_SEED, g, group,
                                        request.args.get("board"),
                                        request.args.get("sport"))
        return render_template("jhsaa_coach_records.html", active="High School",
                               view=view, gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/repeat-champions")
    def jhsaa_repeat_champions():
        """Repeat individual state champions — the same career fold over the six
        flighted draws. A doubles title credits each partner INDIVIDUALLY, because
        a player can win with different partners in different years and that is one
        career; the partner is shown per title as context."""
        gender, label, u, g, group, _year = _jh_scope_args()
        view = jhsaa_repeat_individual_champions(DEFAULT_SEED, g, group)
        return render_template("jhsaa_repeat_champions.html", active="High School",
                               view=view, gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/career-wins")
    def jhsaa_career_wins():
        """Most career wins — players (owner request, 2026-08): the association's
        top of all time by match wins over a high-school career, a dropdown
        switching Singles / Doubles / Overall. Class-blind like every career
        surface; on the History sub-rail with the other career rolls."""
        gender, label, u, g, group, _year = _jh_scope_args()
        cat = request.args.get("cat")
        # The fold behind this page (`world.jhsaa_career_wins`) parses every
        # archived varsity line in `world_jhsaa_dual` — minutes cold on a deep
        # save — so it is deferred like every other heavy board: the module
        # memo is the publish side, and the refresh lands on the warm cache.
        import app.world as wd
        w = wd.load_world(DEFAULT_SEED)
        if w:
            ckey = ("careerwins", g)
            wid = w["id"]
            job = _jh_deferred(ckey, lambda: wd.jhsaa_career_wins(wid, g))
            if job is None:
                return _jh_building("the career wins board")
            _jh_job_pop(ckey)
        view = jhsaa_career_wins_view(DEFAULT_SEED, g, cat, group)
        return render_template("jhsaa_career_wins.html", active="High School",
                               view=view, gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/program-wins")
    def jhsaa_program_wins():
        """Most program wins — the all-time W-L board, one row per program, in the
        Title Board's sortable-table format but a SEPARATE view (owner request,
        2026-08): trophies and wins are different questions."""
        gender, label, u, g, group, year = _jh_scope_args()
        # Same career fold behind it as /jhsaa/career-wins — same deferred key,
        # so whichever board is opened first warms the memo for both.
        import app.world as wd
        w = wd.load_world(DEFAULT_SEED)
        if w:
            ckey = ("careerwins", g)
            wid = w["id"]
            job = _jh_deferred(ckey, lambda: wd.jhsaa_career_wins(wid, g))
            if job is None:
                return _jh_building("the program wins board")
            _jh_job_pop(ckey)
        view = jhsaa_program_wins_view(DEFAULT_SEED, g, group, year)
        return render_template("jhsaa_program_wins.html", active="High School",
                               view=view, gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/retired-programs")
    def jhsaa_retired():
        """Retired programs — every school that no longer sponsors this gender's
        tennis, one row per program, grouped by the last season it played.

        Under History beside the champions grid and the title board: it answers
        "where did this program go and when" without scanning old state brackets
        for a name that vanished."""
        gender, label, u, g, group, _year = _jh_scope_args()
        view = jhsaa_retired_view(DEFAULT_SEED, g, group)
        return render_template("jhsaa_retired.html", active="High School", view=view,
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa")
    def jhsaa_front():
        """‼️ THE ASSOCIATION FRONT PAGE (owner spec 2026-09) — an editorial front
        door, not a dashboard: a facts strip, one lead story, a short feed, the
        players and programs desks, one chart, the record book, and the doors into
        every section. Association-wide, both genders, no class picker: the class
        becomes relevant when you enter a class (`/jhsaa/class`). Every headline is
        a deterministic detector over the archive (`app.jhsaa_desk`), never prose."""
        gender, label, u, g, group, year = _jh_scope_args()
        view = jhsaa_front_view(DEFAULT_SEED, g, year)
        return render_template("jhsaa_front.html", active="High School", view=view,
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/paper")
    def jhsaa_paper():
        """THE PAPER (`app.jhsaa_paper`): an area daily's coverage of one season,
        one dated edition at a time, so the season reads as it happened. `ed` is
        the edition number; `area` picks (and remembers) the circulation area."""
        gender, label, u, g, group, year = _jh_scope_args()
        view = jhsaa_paper_view(DEFAULT_SEED, g, year, request.args.get("area"),
                                request.args.get("ed", type=int))
        area = view.get("area")
        return render_template(
            "jhsaa_paper.html", active="High School", view=view, gender=gender, u=u,
            uni_label=label,
            school_href=lambda n: url_for("jhsaa_school", u=u, school=n, g=g),
            edition_href=lambda k: url_for("jhsaa_paper", u=u, g=g, year=year,
                                           area=area, ed=k))

    @app.route("/jhsaa/paper/write", methods=["POST"])
    def jhsaa_paper_write():
        """Start writing every unwritten edition through `ed`, in order, on a
        background thread (the request thread is never held). Needs
        ANTHROPIC_API_KEY in the server's environment."""
        import app.jhsaa_paper as paper
        gender, label, u, g, group, year = _jh_scope_args()
        w = wd.get_or_create(DEFAULT_SEED)
        yr = year if year is not None else max(wd.jhsaa_years(w["id"], g) or [w["year"]])
        area = request.form.get("area") or ""
        through = request.form.get("ed", type=int) or 0
        if paper.can_write_in_app() and area:
            paper.start_writing(w["id"], yr, g, area, through)
        return redirect(url_for("jhsaa_paper", u=u, g=g, year=year, area=area, ed=through))

    @app.route("/jhsaa/class")
    def jhsaa_page():
        """A classification's home: its state tournament as the dominant object, its
        awards beside it, its districts below. Was `/jhsaa` until the front page
        (above) took the door; the endpoint name is unchanged so every link holds."""
        gender, label, u, g, group, year = _jh_scope_args()
        view = jhsaa_view(DEFAULT_SEED, g, group, year)
        return render_template("jhsaa.html", active="High School", view=view,
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/bracket")
    def jhsaa_bracket():
        """The full state draw, on the SAME server-positioned tree the NCAA bracket
        and the Preseason NIT use — never a third bracket implementation."""
        gender, label, u, g, group, year = _jh_scope_args()
        view = jhsaa_bracket_view(DEFAULT_SEED, g, group, year)
        return render_template("jhsaa_bracket.html", active="High School", view=view,
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/medal/<path:name>")
    def jhsaa_medal(name):
        """The individual-tournament finish icons — licensed Noun Project art the
        owner supplied, living in `data/jhsaa/medals`.

        Served from `data/` rather than copied into `static/`: that directory is
        where the owner put them and where they are licensed and replaced, and a
        second copy under `static/` would be a second source of truth for a binary
        nobody would think to re-sync. `send_from_directory` resolves against the
        directory and rejects traversal, so the `<path:>` cannot escape it."""
        from flask import send_from_directory
        root = os.path.join(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))), "data", "jhsaa", "medals")
        return send_from_directory(root, name, max_age=60 * 60 * 24 * 30)

    @app.route("/jhsaa/individuals")
    def jhsaa_individuals():
        """The individual state tournaments — one flight's draw, on the SAME
        server-positioned tree the team bracket uses.

        `flight` is a scope of its own and rides in the query string beside the
        section's gender/class/season, so the header's scope switches carry it (see
        `jh_scope_url`) and swapping class keeps the flight you were reading."""
        gender, label, u, g, group, year = _jh_scope_args()
        view = jhsaa_individual_view(DEFAULT_SEED, g, group,
                                     request.args.get("flight"), year)
        return render_template("jhsaa_individuals.html", active="High School",
                               view=view, gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/jv-state")
    def jhsaa_jv_state():
        """The JV Team State Tournament — statewide, classless, one champion a gender.

        Class-blind like the TOC and, like it, still taking `group`: the class rail is
        the section's scope MEMORY, and dropping it here would send you back to 9A
        rather than to the class you were browsing."""
        gender, label, u, g, group, year = _jh_scope_args()
        return render_template("jhsaa_jv_state.html", active="High School",
                               view=jhsaa_jv_state_view(DEFAULT_SEED, g, group, year,
                                                        request.args.get("region")),
                               gender=gender, uni_label=label, u=u)

    # ---- RECLASSIFICATION (owner spec 2026-09, app/jhsaa_reclass.py) ----------
    def _rc_back(msg: str = ""):
        _, _, _, u = _universe(request)
        g = request.form.get("g") or request.args.get("g") or ""
        group = request.form.get("group") or request.args.get("group") or ""
        args = {"u": u}
        if g:
            args["g"] = g
        if group:
            args["group"] = group        # the page is scoped by class; stay in it
        if msg:
            args["msg"] = msg
        return redirect(url_for("jhsaa_reclassification", **args))

    @app.route("/jhsaa/reclassification")
    def jhsaa_reclassification():
        """The cycle's proposal page: every pooled school with its evidence and
        proposed class, the geography moves, counts before/after, the league each
        mover lands in; veto / pin / add per row; commit, dismiss, run now."""
        gender, label, u, g, group, year = _jh_scope_args()
        from app import jhsaa_reclass as rc
        return render_template("jhsaa_reclass.html", active="High School",
                               view=jhsaa_reclass_view(DEFAULT_SEED, g, group, year),
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/reclassification/run", methods=["POST"])
    def jhsaa_reclass_run():
        from app import jhsaa_reclass as rc
        w = wd.load_world(DEFAULT_SEED)
        if not w:
            return _rc_back("No world yet.")
        rc.open_proposal(w, force=bool(request.form.get("rebuild")))
        return _rc_back("Proposal built." if not request.form.get("rebuild") else "Proposal rebuilt.")

    @app.route("/jhsaa/reclassification/edit", methods=["POST"])
    def jhsaa_reclass_edit():
        from app import jhsaa_reclass as rc
        w = wd.load_world(DEFAULT_SEED)
        school = (request.form.get("school") or "").strip()
        action = request.form.get("action") or ""
        to = (request.form.get("to") or "").strip()
        if w and school and action:
            rc.edit(w, school, action, to)
        return _rc_back()

    @app.route("/jhsaa/reclassification/config", methods=["POST"])
    def jhsaa_reclass_config():
        from app import jhsaa_reclass as rc
        vals = {}
        for key in ("cycle", "success_pp", "futility_floor", "futility_pu",
                    "success_pp_b", "futility_pu_b", "success_pp_g", "futility_pu_g",
                    "success_pp_n", "futility_pu_n"):
            vals[key] = (request.form.get(key) or "").strip()
        # the kill switch is a checkbox: absent from the form means off
        vals["enabled"] = "1" if request.form.get("enabled") else "0"
        for key in ("group_areas", "repatriate_areas", "join_areas", "join_schools"):
            vals[key] = [x.strip() for x in (request.form.get(key) or "").split(",")]
        rc.set_config(vals)
        w = wd.load_world(DEFAULT_SEED)
        if w and rc.pending(w["id"]):
            rc.open_proposal(w, force=True)
        return _rc_back("Coefficients saved.")

    @app.route("/jhsaa/reclassification/commit", methods=["POST"])
    def jhsaa_reclass_commit():
        from app import jhsaa_reclass as rc
        w = wd.load_world(DEFAULT_SEED)
        if not w:
            return _rc_back("No world yet.")
        res = rc.commit(w)
        if res.get("ok"):
            # The seed file changed under every cache: schools, leagues, rosters.
            reset_all()
        return _rc_back(f"Committed {res.get('moves', 0)} moves." if res.get("ok")
                        else res.get("msg", "Nothing to commit."))

    @app.route("/jhsaa/reclassification/dismiss", methods=["POST"])
    def jhsaa_reclass_dismiss():
        from app import jhsaa_reclass as rc
        w = wd.load_world(DEFAULT_SEED)
        if w:
            rc.dismiss(w)
        return _rc_back("Proposal dismissed.")

    # ---- THE RISING-FRESHMAN PORTAL (JHSAA rule 2100, app/jhsaa_portal.py) -----
    def _jp_back(msg: str = ""):
        _, _, _, u = _universe(request)
        g = request.form.get("g") or request.args.get("g") or ""
        group = request.form.get("group") or request.args.get("group") or ""
        args = {"u": u}
        if g:
            args["g"] = g
        if group:
            args["group"] = group        # the page is scoped by class; stay in it
        district = request.form.get("district") or request.args.get("district") or ""
        if district:
            args["district"] = district  # and to the league that was on screen
        if msg:
            args["msg"] = msg
        return redirect(url_for("jhsaa_portal", **args))

    @app.route("/jhsaa/portal")
    def jhsaa_portal():
        """The held proposal: every early participant without a projected V1
        seat, the destination the cascade picked and the other V1 seats in the
        same tier; redirect / drop per row; commit, dismiss, run now."""
        gender, label, u, g, group, year = _jh_scope_args()
        return render_template("jhsaa_portal.html", active="High School",
                               view=jhsaa_portal_view(DEFAULT_SEED, g, group, year,
                                                      request.args.get("district")),
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/portal/run", methods=["POST"])
    def jhsaa_portal_run():
        from app import jhsaa_portal as jp
        w = wd.load_world(DEFAULT_SEED)
        if not w:
            return _jp_back("No world yet.")
        cur = jp.open_proposal(w, lab=_jhsaa_lab_mode(), force=bool(request.form.get("rebuild")))
        return _jp_back("Proposal built." if cur else "Nobody needs a move — nothing to hold on.")

    @app.route("/jhsaa/portal/edit", methods=["POST"])
    def jhsaa_portal_edit():
        from app import jhsaa_portal as jp
        w = wd.load_world(DEFAULT_SEED)
        pid = (request.form.get("pid") or "").strip()
        action = request.form.get("action") or ""
        to = (request.form.get("to") or "").strip()
        if w and pid and action:
            jp.edit(w, pid, action, to)
        return _jp_back()

    @app.route("/jhsaa/portal/commit", methods=["POST"])
    def jhsaa_portal_commit():
        from app import jhsaa_portal as jp
        w = wd.load_world(DEFAULT_SEED)
        if not w:
            return _jp_back("No world yet.")
        res = jp.commit(w)
        if res.get("ok"):
            reset_all()          # transfer records changed under every roster cache
        return _jp_back(f"Committed {res.get('moves', 0)} moves." if res.get("ok")
                        else res.get("msg", "Nothing to commit."))

    @app.route("/jhsaa/portal/dismiss", methods=["POST"])
    def jhsaa_portal_dismiss():
        from app import jhsaa_portal as jp
        w = wd.load_world(DEFAULT_SEED)
        if w:
            jp.dismiss(w)
        return _jp_back("Proposal dismissed — nobody moves.")

    @app.route("/jhsaa/realignments/ledger", methods=["POST"])
    def jhsaa_realignments_ledger():
        """Rewrite data/jhsaa/realignments/ from the database — every committed
        cycle. The files are untracked in the checkout until the owner commits
        them, so a fresh checkout loses them while the save keeps the cycles."""
        from app import jhsaa_reclass as rc
        w = wd.load_world(DEFAULT_SEED)
        if w:
            rc.write_ledger(w["id"])
        g = request.form.get("g") or "girls"
        return redirect(url_for("jhsaa_realignments", u=request.form.get("u") or None, g=g))

    @app.route("/jhsaa/realignments")
    def jhsaa_realignments():
        """Committed cycles on the History sub-rail — an index of years, and the
        one cycle `?cycle=<season year>` names (the newest by default)."""
        gender, label, u, g, group, _year = _jh_scope_args()
        cycle = request.args.get("cycle", type=int)
        return render_template("jhsaa_realignments.html", active="High School",
                               view=jhsaa_realignments_view(DEFAULT_SEED, g, group, cycle),
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/toc")
    def jhsaa_toc():
        """The Tournament of Champions — its own bracket, per gender."""
        gender, label, u, g, group, year = _jh_scope_args()
        return render_template("jhsaa_toc.html", active="High School",
                               view=jhsaa_toc_view(DEFAULT_SEED, g, year, group),
                               gender=gender, uni_label=label, u=u)

    @app.route("/jhsaa/programs")
    def jhsaa_programs():
        """The JHSAA program explorer (owner rule 2026-09) — every program as one
        row; grouping, facets, search, a persistent multi-selection and a sticky
        action bar all live in the browser over one JSON payload. The single-
        program editor is a side panel off a row, not the page. Tier DEFINITIONS
        live on their own sub-page (`jhsaa_program_tiers`): they are not a slice
        of this table."""
        gender, label, u, g, group, year = _jh_scope_args()
        from app import jhsaa as _jh
        resp = make_response(render_template(
            "jhsaa_editor.html", active="HS Programs",
            view=jhsaa_scope_view(DEFAULT_SEED, g, group, year),
            ed=_jh.program_explorer(),
            # The scope rail's class switch lands here with `group` in the URL; the
            # page seeds its Class facet from it so the rail filters the table
            # (the chips can still widen to several classes after). Absent, the
            # browser's remembered facets stand.
            rail_group=group or "",
            flash=request.cookies.get("jh_bulk_result", ""),
            gender=gender, u=u, uni_label=label))
        if request.cookies.get("jh_bulk_result"):
            resp.delete_cookie("jh_bulk_result")
        return resp

    @app.route("/jhsaa/programs/tiers")
    def jhsaa_program_tiers():
        """The talent-tier TABLE — keys, labels, ranges, roll weights. Its own
        page because it defines the ladder every program is placed on; it is
        not a way of slicing the program table, and sat under it as one more
        panel on a page already doing four jobs."""
        gender, label, u, g, group, year = _jh_scope_args()
        from app import jhsaa as _jh
        return render_template(
            "jhsaa_tiers.html", active="HS Programs",
            view=jhsaa_scope_view(DEFAULT_SEED, g, group, year),
            tiers=_jh.band_tiers(), tier_counts=_jh.band_board()["counts"],
            gender=gender, u=u, uni_label=label)

    # ---- deferred heavy builds (owner rule 2026-08) --------------------------
    # The scouting tools (census searches, the cohort finder, propose, the
    # underplayed board) each cost 10-40s of full-gender roster building. On
    # the ONE gthread that outlives the worker timeout, so a click "just spins
    # and never loads". The lab's background-job idea, generalised: the build
    # runs in a daemon thread publishing into the function's own memo cache;
    # the request waits a couple of seconds and either proceeds (done — cache
    # hit) or answers a light self-refreshing page. The worker is never held,
    # health stays green, and the refresh lands on the warm cache.
    _jh_jobs: dict = {}
    _jh_jobs_lock = __import__("threading").Lock()

    def _jh_deferred(key: tuple, fn, wait: float = 2.5):
        """Run `fn` once per `key` in the background. Returns the finished job
        dict ({"result", "error"}) or None while still building. A finished
        warm-style job is popped by the caller via `_jh_job_done`."""
        import threading
        with _jh_jobs_lock:
            job = _jh_jobs.get(key)
            if job is None:
                job = {"result": None, "error": None,
                       "ev": threading.Event()}
                _jh_jobs[key] = job

                def _run():
                    try:
                        job["result"] = fn()
                    except Exception as e:      # surfaced on the page, not lost
                        job["error"] = str(e)
                    finally:
                        job["ev"].set()
                threading.Thread(target=_run, name=f"jh-job-{key[0]}",
                                 daemon=True).start()
        job["ev"].wait(wait)
        return job if job["ev"].is_set() else None

    def _jh_job_pop(key: tuple) -> None:
        with _jh_jobs_lock:
            _jh_jobs.pop(key, None)

    def _jh_building(what: str = "this search"):
        """The building interstitial — same shape as the cold-start loader, but
        it refreshes the SAME url (query string included), so it lands on the
        finished result without the reader doing anything."""
        return Response(
            "<!doctype html><meta charset='utf-8'>"
            "<meta http-equiv='refresh' content='2.5'>"
            "<title>Building…</title>"
            "<body style='font-family:sans-serif;display:flex;flex-direction:column;"
            "align-items:center;justify-content:center;height:90vh;gap:12px'>"
            "<div style='width:34px;height:34px;border:4px solid #ccd;"
            "border-top-color:#26b;border-radius:50%;"
            "animation:s 1s linear infinite'></div>"
            "<style>@keyframes s{to{transform:rotate(360deg)}}</style>"
            f"<div style='font-weight:600'>Building {what}…</div>"
            "<div style='color:#889;font-size:13px;max-width:340px;text-align:center'>"
            "A deep save takes 15-40 seconds the first time. This page refreshes "
            "itself and lands on the results; later searches are instant.</div>"
            "</body>")

    def _jh_census_gate(g: str, what: str):
        """The shared deferred-census check for the three census-backed boards.
        Returns a building page to send back, or None when the census is warm."""
        from app.web import state as _state
        genders = ("boys", "girls") if g == "all" else (g,)
        for gg in genders:
            key = ("census", gg)
            job = _jh_deferred(key, (lambda x: (lambda: _state._jhsaa_all_players(
                DEFAULT_SEED, x)))(gg))
            if job is None:
                return _jh_building(what)
            _jh_job_pop(key)                 # done: the memo cache holds it now
        return None

    @app.route("/jhsaa/players")
    def jhsaa_players():
        """Searchable directory of every JHSAA player — talent/potential visibility
        the college side already had via Portal Search, ported here (owner request)."""
        gender, label, u, _g, _group, year = _jh_scope_args()
        g = request.args.get("gender", _g)
        if g not in ("boys", "girls", "all"):
            g = _g
        group = request.args.get("group", "All")
        district = request.args.get("district", "All")
        grade = request.args.get("grade", "All")
        sort = request.args.get("sort", "ceiling")
        q = request.args.get("q", "")
        # ‼️ NOTHING LOADS UNTIL ASKED (owner rule 2026-08): the directory used
        # to build the full-association census on every tab click — "preloading
        # a bunch of kids I don't need". The page opens instantly with the
        # controls; Search (hidden find=1) runs the query. The dropdowns are
        # served from cheap statics (`load_schools` for districts), never the
        # census.
        if request.args.get("find"):
            building = _jh_census_gate(g, "the player directory")
            if building:
                return building
            res = jhsaa_players_search(DEFAULT_SEED, g, group=group,
                                       district=district, grade=grade,
                                       sort=sort, q=q)
            pg = paginate(res["rows"], request.args.get("page", 1))
        else:
            import app.jhsaa as _jh
            gg = ("boys", "girls") if g == "all" else (g,)
            res = {"total": 0, "groups": ["All"] + list(_jh.GROUPS),
                   "districts": ["All"] + sorted(
                       {s.district for x in gg for s in _jh.load_schools(x)
                        if group in ("All", s.group)}),
                   "grades": ["All", "9", "10", "11", "12"]}
            pg = None
        # `group` is this page's own class FILTER and also the header's class rail —
        # one control, so the rail must show what the filter is set to ("All" is not
        # a class, and falls back to the first).
        #
        # ‼️ AND THE SEASON MUST BE CARRIED. The scope bar's season control now keeps
        # you on this page, so dropping `year` here rebuilt the scope on the LATEST
        # season and the dropdown snapped back the moment you used it. The directory
        # itself reads the CURRENT roster for every program (`jhsaa_players_search` —
        # it is a live scouting view, not an archive), so the season is scope memory
        # for the way out; the page says so under its title rather than implying the
        # roster is the one that played that year.
        scope_view = jhsaa_scope_view(DEFAULT_SEED, g if g != "all" else _g, group, year)
        return render_template("jhsaa_players.html", active="High School",
                               view=scope_view,
                               rows=pg.items if pg is not None else None,
                               p=pg, total=res["total"],
                               gender=gender, gender_f=g, group=group, district=district,
                               grade=grade, sort=sort, q=q,
                               groups=res["groups"], districts=res["districts"],
                               grades=res["grades"], u=u, uni_label=label)

    @app.route("/jhsaa/misapplied")
    def jhsaa_misapplied():
        """Talent mismatches — players whose ceiling clears their classification's
        own typical level, the JHSAA analogue of the college Underplaced board."""
        gender, label, u, _g, _group, year = _jh_scope_args()
        g = request.args.get("gender", _g)
        if g not in ("boys", "girls", "all"):
            g = _g
        group = request.args.get("group", "All")
        sort = request.args.get("sort", "gap")
        grade = request.args.get("grade", "All")
        # Nothing loads until asked (the Players directory's rule) — the census
        # behind this board is the same full-association build.
        if request.args.get("find"):
            building = _jh_census_gate(g, "the mismatch board")
            if building:
                return building
            res = jhsaa_misapplied_players(DEFAULT_SEED, g, group=group,
                                           sort=sort, grade=grade)
            pg = paginate(res["rows"], request.args.get("page", 1))
        else:
            import app.jhsaa as _jh0
            res = {"total": 0, "groups": ["All"] + list(_jh0.GROUPS),
                   "grades": ["All", 9, 10, 11, 12]}
            pg = None
        scope_view = jhsaa_scope_view(DEFAULT_SEED, g if g != "all" else _g, group, year)
        import app.jhsaa as _jh
        dest_schools = sorted({s.name
                               for x in (("boys", "girls") if g == "all" else (g,))
                               for s in _jh.load_schools(x)})
        return render_template("jhsaa_misapplied.html", active="High School",
                               view=scope_view,
                               rows=pg.items if pg is not None else None,
                               p=pg, total=res["total"],
                               gender=gender, gender_f=g, group=group, sort=sort,
                               grade=grade, grades=res["grades"],
                               groups=res["groups"], u=u, uni_label=label,
                               dest_schools=dest_schools,
                               bulk_g=g if g != "all" else _g)

    @app.route("/jhsaa/lineup-lab")
    def jhsaa_lineup_lab_route():
        """Deal mismatched talent into hypothetical squads for a target
        classification and rank them against that classification's real programs."""
        gender, label, u, _g, _group, _year = _jh_scope_args()
        g = request.args.get("gender", _g)
        if g not in ("boys", "girls", "all"):
            g = _g
        import app.jhsaa as _jh
        target = request.args.get("group", "5A")
        if target not in _jh.GROUPS:
            target = "5A"
        pool = request.args.get("pool", "mismatched")
        n_squads = max(1, min(10, request.args.get("squads", 3, type=int) or 3))
        grades = request.args.get("grades", "all")
        from_group = request.args.get("from_group", "All")
        if from_group != "All" and from_group not in _jh.GROUPS:
            from_group = "All"
        min_ovr = request.args.get("min_ovr", type=int)
        max_ovr = request.args.get("max_ovr", type=int)
        min_pot = request.args.get("min_pot", type=int)
        max_pot = request.args.get("max_pot", type=int)
        q = request.args.get("q", "")
        # Nothing loads until asked — Build (hidden find=1) runs the census.
        from .state import JHSAA_LAB_GRADE_POOLS
        if request.args.get("find"):
            building = _jh_census_gate(g, "the lineup lab")
            if building:
                return building
            lab = jhsaa_lineup_lab(DEFAULT_SEED, g, target_group=target,
                                   pool=pool, n_squads=n_squads, grades=grades,
                                   from_group=from_group, min_ovr=min_ovr,
                                   max_ovr=max_ovr, min_pot=min_pot,
                                   max_pot=max_pot, q=q)
            pg = paginate(lab["cands"], request.args.get("page", 1))
        else:
            lab, pg = None, None
        scope_view = jhsaa_scope_view(DEFAULT_SEED, g if g != "all" else _g)
        return render_template("jhsaa_lineup_lab.html", active="High School",
                               view=scope_view, lab=lab, gender=gender, gender_f=g,
                               target=target, pool=pool, n_squads=n_squads,
                               grades=grades, from_group=from_group,
                               min_ovr=min_ovr, max_ovr=max_ovr, min_pot=min_pot,
                               max_pot=max_pot, q=q,
                               cand_rows=pg.items if pg is not None else None,
                               p=pg, total=lab["total"] if lab else 0,
                               grade_pools=[(k, lbl) for k, (lbl, _)
                                            in JHSAA_LAB_GRADE_POOLS.items()],
                               groups=list(_jh.GROUPS), u=u, uni_label=label,
                               dest_schools=sorted(
                                   {s.name
                                    for x in (("boys", "girls") if g == "all" else (g,))
                                    for s in _jh.load_schools(x)}),
                               bulk_g=g if g != "all" else _g)

    @app.route("/jhsaa/cohorts")
    def jhsaa_cohorts():
        """The reserve-cohort finder — programs whose RESERVE group is itself a
        varsity-caliber team, and the weak hosts such a cohort could spend a
        varsity season at (BRIEF-jhsaa-reserve-cohort-mobility.md). Read-only:
        it computes nothing until asked (`find=1` — a full-gender roster build
        behind it), decides nothing, and its only action is sending a cohort's
        players into the ordinary transfer batch."""
        gender, label, u, g, _group, _year = _jh_scope_args()
        import app.world as wd
        from app import jhsaa as _jh
        csize = request.args.get("cohort", default=_jh.RESERVE_COHORT_SIZE,
                                 type=int)
        sgroup = request.args.get("sgroup", "All")
        minc = request.args.get("minc", type=float)
        res, year, src_pg = None, None, None
        w = wd.load_world(DEFAULT_SEED)
        if w:
            latest = wd.jhsaa_latest_season_year(w["id"], g)
            # NEXT season, the clearing rule: graduation and the incoming
            # freshman class are already in every ladder the finder reads.
            year = (latest + 1) if latest else wd.jhsaa_season_year(w)
            if request.args.get("find"):
                # Deferred off the request thread; the memoised finder is the
                # publish side, so the refresh lands on a 2ms cache hit.
                key = ("cohorts", g, year, csize)
                salt = wd.active_salt(DEFAULT_SEED)
                job = _jh_deferred(key, lambda: _jh.reserve_cohorts(
                    g, year, salt, cohort_size=csize))
                if job is None:
                    return _jh_building("the cohort finder")
                _jh_job_pop(key)
                if job["error"]:
                    raise RuntimeError(job["error"])
                res = _jh.reserve_cohorts(g, year, salt, cohort_size=csize)
                # Filter first, then paginate — every reported source stays
                # reachable (a hard slice hid everything past #40).
                srcs = [s for s in res["sources"]
                        if sgroup in ("All", s["group"])
                        and (minc is None or s["cohort_mean"] >= minc)]
                src_pg = paginate(srcs, request.args.get("page", 1))
        scope_view = jhsaa_scope_view(DEFAULT_SEED, g)
        return render_template("jhsaa_cohorts.html", active="High School",
                               view=scope_view, res=res, year=year,
                               cohort=csize, gender=gender, u=u, g=g,
                               uni_label=label, sgroup=sgroup, minc=minc,
                               src_pg=src_pg, groups=["All"] + list(_jh.GROUPS),
                               dest_schools=sorted(s.name
                                                   for s in _jh.load_schools(g)))

    @app.route("/jhsaa/realism")
    def jhsaa_realism():
        """Scoreline realism — the archived season's set scores against the real
        Oregon HS target the match profile was calibrated on (a Juniors tab,
        owner request 2026-08). A fold over the archive; nothing simulated on
        the request thread — the sim-side counterpart is
        scripts/jhsaa_scoreline_benchmark.py."""
        gender, label, u, g, group, year = _jh_scope_args()
        import app.world as wd
        # The BY-OVR-GAP-BAND comparison rebuilds every roster of two seasons to
        # resolve the archive's names to OVRs (~20 s cold) — deferred like every
        # other full-gender build, with `world._gapband_cache` as the publish
        # side, so the refresh after "Compare by gap band" is a memo hit and the
        # view only reads. The set histograms above it stay instant.
        bands = bool(request.args.get("bands"))
        w = wd.load_world(DEFAULT_SEED) if bands else None
        if bands and w:
            years = wd.jhsaa_years(w["id"], g)
            yr = year if year is not None else (years[0] if years else None)
            if yr in years:
                i = years.index(yr)
                py = years[i + 1] if i + 1 < len(years) else None
                wid, salt = w["id"], wd.active_salt(DEFAULT_SEED)
                ckey = ("gapbands", g, yr)

                def _build():
                    wd.jhsaa_gap_bands(wid, yr, g, salt)
                    if py is not None:
                        wd.jhsaa_gap_bands(wid, py, g, salt)
                    return True
                job = _jh_deferred(ckey, _build)
                if job is None:
                    return _jh_building("the gap-band comparison")
                _jh_job_pop(ckey)
        view = jhsaa_realism_view(DEFAULT_SEED, g, group, year, bands=bands)
        return render_template("jhsaa_realism.html", active="High School",
                               view=view, gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/flights")
    def jhsaa_flights():
        """Flight efficiency — every program's win rate at every flight against
        the rate the two sides' grades predicted (owner request 2026-09). The
        fold rebuilds the season's rosters to resolve names (~20 s cold), so it
        runs behind the deferred job like the gap-band comparison; the view
        only reads the memo."""
        gender, label, u, g, group, year = _jh_scope_args()
        import app.world as wd
        w = wd.load_world(DEFAULT_SEED)
        if w:
            years = wd.jhsaa_years(w["id"], g)
            yr = year if year is not None else (years[0] if years else None)
            if yr in years:
                wid, salt = w["id"], wd.active_salt(DEFAULT_SEED)
                ckey = ("flighteff", g, yr)
                job = _jh_deferred(ckey, lambda: wd.jhsaa_flight_efficiency(wid, yr, g, salt))
                if job is None:
                    return _jh_building("the flight table")
                _jh_job_pop(ckey)
        sort = request.args.get("sort") or "delta"
        dir_ = "asc" if request.args.get("dir") == "asc" else "desc"
        min_n = request.args.get("min", type=int)
        view = jhsaa_flights_view(DEFAULT_SEED, g, group, year, sort=sort, dir=dir_,
                                  min_n=min_n if min_n is not None else 10,
                                  slot=(request.args.get("slot") or None))
        return render_template("jhsaa_flights.html", active="High School",
                               view=view, gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/transfers")
    def jhsaa_transfers():
        """Every recorded JHSAA offseason transfer — the index the Juniors nav
        links to. Adding a move happens from the player's own card (it already
        has the school/pid/entry context); this page is where to find/undo one."""
        gender, label, u, g, group, year = _jh_scope_args()
        from app import jhsaa as _jh
        from app import overrides as ov
        import app.world as wd
        # Candidates search is a full-gender build (`jhsaa_underplayed`) —
        # deferred like every other heavy search; its module memo is the
        # publish side, so the refresh after "Find candidates" is a cache hit.
        w = wd.load_world(DEFAULT_SEED)
        if w and request.values.get("find"):
            ckey = ("underplayed", g)
            salt = wd.active_salt(DEFAULT_SEED)
            wid = w["id"]
            job = _jh_deferred(ckey, lambda: wd.jhsaa_underplayed(wid, g, salt))
            if job is None:
                return _jh_building("the candidates board")
            _jh_job_pop(ckey)
        extras = _jh_transfer_extras(g)
        # Pre-warm the pid index the batch POSTs resolve against (both genders,
        # next season) — fire-and-forget: a POST can't show a building page, so
        # its cache is warmed while the owner is still reading this one.
        if extras["next_year"] and w:
            ny, salt = extras["next_year"], wd.active_salt(DEFAULT_SEED)
            for gg in ("boys", "girls"):
                k = ("pididx", gg, ny)
                if _jh_deferred(k, (lambda x: (lambda: _jh.roster_pid_index(
                        x, ny, salt)))(gg), wait=0.01):
                    _jh_job_pop(k)
        # "Propose destinations" — the clearing-market generator over the found
        # candidates (BRIEF-jhsaa-opportunity-clearing-market.md): lateral first,
        # down a competitive level only when nothing lateral has a varsity seat,
        # projected against NEXT season's rosters so the incoming freshman class
        # is already in the ladder the arrival must crack. It only PREFILLS the
        # batch: the owner reviews, edits and applies like any pasted slate.
        # Deferred WITH its result kept (unlike the warm-style jobs): the run is
        # ~3 full-gender builds, and the key carries the transfer fingerprint so
        # an Apply invalidates it naturally.
        if (request.args.get("propose") and extras["candidates"] is not None
                and extras["next_year"]):
            pkey = ("propose", g, extras["next_year"], extras["mm"],
                    extras["gr"], extras["maxper"], extras["drop"],
                    ov.jhsaa_transfer_version())
            cands, ny = extras["candidates"], extras["next_year"]
            maxper, drop = max(1, extras["maxper"]), max(0, min(6, extras["drop"]))
            salt = wd.active_salt(DEFAULT_SEED)

            def _propose():
                props = _jh.clearing_proposals(g, ny, salt, candidates=cands,
                                               max_per_school=maxper,
                                               max_drop=drop)
                lines, pairs = [], []
                for r in props:
                    if r["to"]:
                        lines.append(f"# {r['name']} — {r['from_group']} "
                                     f"{r['from']} → {r['to_group']} {r['to']} "
                                     f"(proj. #{r['slot']}, OVR {r['ovr']})")
                        lines.append(f"{r['pid']}, {r['to']}")
                        pairs.append((r["pid"], r["to"]))
                    else:
                        lines.append(f"# NO home found: {r['name']} — "
                                     f"{r['from_group']} {r['from']} "
                                     f"(OVR {r['ovr']}) — place by hand")
                report = (_jh.transfer_batch(pairs, ny, salt) if pairs else [])
                placed = sum(1 for r in props if r["to"])
                return {"report": report, "batch_text": "\n".join(lines),
                        "report_head": (f"Proposed homes for {placed} of "
                                        f"{len(props)} candidates — review, "
                                        f"edit, then Apply."),
                        "batch_year": ny}
            job = _jh_deferred(pkey, _propose)
            if job is None:
                return _jh_building("the destination proposals")
            if job["error"]:
                _jh_job_pop(pkey)
                raise RuntimeError(job["error"])
            extras.update(job["result"])
        return render_template("jhsaa_transfers.html", active="HS Transfers",
                               gender=gender, u=u, uni_label=label, **extras)

    def _jh_transfer_extras(g: str, report=None, batch_text: str = "") -> dict:
        """Everything the transfers page shows beyond the recorded-moves ledger:
        the underplayed-candidates board (computed only when asked — `find=1` —
        the full-gender roster build behind it is seconds, not free) and the
        batch panel's state. Shared by the GET view and the batch POST so both
        render the one template the same way."""
        import app.world as wd
        w = wd.load_world(DEFAULT_SEED)
        season_year = wd.jhsaa_latest_season_year(w["id"], g) if w else None
        next_year = (season_year + 1) if season_year else None
        candidates = None
        mm = request.values.get("mm", default=5, type=int)
        gr = request.values.get("gr", "both")
        if w and season_year and request.values.get("find"):
            board = wd.jhsaa_underplayed(w["id"], g, wd.active_salt(DEFAULT_SEED))
            grades = (9,) if gr == "9" else (10,) if gr == "10" else (9, 10)
            candidates = [r for r in board["rows"]
                          if r["grade"] in grades and r["matches"] <= mm]
        from app import jhsaa as _jh
        return {"g": g, "season_year": season_year, "next_year": next_year,
                "candidates": candidates, "mm": mm, "gr": gr,
                "maxper": request.values.get("maxper", default=2, type=int),
                "drop": request.values.get("drop", default=2, type=int),
                "dest_schools": sorted(s.name for s in _jh.load_schools(g)),
                "report": report, "batch_text": batch_text,
                **_jh_transfer_ledger(next_year)}

    def _jh_transfer_ledger(next_year) -> dict:
        """The ledger the transfers page renders: every PENDING move (this
        offseason — cancelable, so all of them) plus ONE season of history.

        ‼️ A 40-SEASON SAVE HOLDS 11,000+ MOVES, and a move stops mattering when
        the player graduates (owner, 2026-09). The page used to regenerate every
        mover ever recorded to print their name (~20s) and then render all of
        them into the History tab (thousands of rows, three url_for each) on
        every visit — for a tab the owner is not looking at. Names are now
        resolved only for the rows on screen, off the name draw alone, and
        History shows the season picked by `hy` (default: the most recent past
        season; `all` is still there for whoever wants the lot)."""
        from app import jhsaa as _jh
        import app.world as wd
        ledger = _jh.transfer_ledger()
        salt = wd.active_salt(DEFAULT_SEED)
        if next_year:
            pending = [r for r in ledger if (r["year"] or 0) >= next_year]
            past = [r for r in ledger if (r["year"] or 0) < next_year]
        else:
            pending, past = [], ledger
        hist_years = sorted({r["year"] for r in past if r["year"]}, reverse=True)
        hy = request.values.get("hy", "")
        if hy == "all":
            shown = past
        else:
            try:
                pick = int(hy)
            except ValueError:
                pick = hist_years[0] if hist_years else None
            shown = [r for r in past if r["year"] == pick] if pick else []
            hy = str(pick) if pick else ""
        rows = _jh.resolve_transfer_names(pending + shown, salt)
        # A season change is a GET carrying `hy`; the page must land on the
        # History tab it was changed from, not the default Batch tab.
        return {"rows": rows, "hist_years": hist_years, "hy": hy,
                "past_total": len(past),
                "hy_requested": bool(request.values.get("hy"))}

    @app.route("/editor/jhsaa-family", methods=["POST"])
    def editor_jhsaa_family():
        """Associate two players, or drop a tie. The owner's own association —
        there is no suggestion pass anywhere in the app and none may be added.

        A tie is DISPLAY metadata: it renames nobody and changes no roster, so
        unlike an archetype or a play-up it needs no `reset_all()` and cannot
        disturb an archived season."""
        from app import jhsaa as _jh
        gender, _label, u, g, _group, _year = _jh_scope_args()
        # ‼️ THE PLAYER'S GENDER COMES OFF THE FORM, NOT THE SCOPE. `_jh_scope_args`
        # reads `request.args`, and this is a POST with no query string — so it fell
        # back to the universe default ("boys") and every girls' tie failed to
        # resolve. `editor_jhsaa_transfer` reads `gender` from the form for exactly
        # this reason; do the same rather than trusting the scope on a POST.
        g = request.form.get("g") or request.form.get("gender") or g
        pid = request.form.get("jh_pid", "")
        school = request.form.get("jh_player_school", "")
        action = request.form.get("do", "add")
        if action == "remove":
            res = _jh.family_remove(request.form.get("family_id", ""),
                                    request.form.get("drop_pid", ""))
        else:
            # Each member gets its OWN lookup context: this page's player lives in
            # the page's gender and season, the chosen one in whatever gender and
            # season the picker was showing. Sharing one context breaks precisely
            # the cross-gender and cross-era ties this exists for. Naming both
            # schools also makes resolution two roster builds, not a scan.
            res = _jh.family_add(
                pid, request.form.get("other_pid", ""),
                request.form.get("relation", "sibling"),
                request.form.get("label", "").strip(),
                request.form.get("note", "").strip(),
                salt=wd.active_salt(DEFAULT_SEED),
                where_a={"gender": g, "school": school,
                         "year": (lambda _y: _y + wd.display_offset() if _y is not None else _y)(
                    request.form.get("player_season", type=int))},
                where_b={"gender": request.form.get("fam_g", g),
                         "school": request.form.get("fam_school", ""),
                         "year": request.form.get("fam_season", type=int)})
        resp = redirect(url_for("jhsaa_player", school=school, pid=pid, u=u, g=g))
        resp.set_cookie("jh_family_result", res.get("msg", ""), max_age=30,
                        samesite="Lax")
        return resp

    @app.route("/editor/jhsaa-transfer-batch", methods=["POST"])
    def editor_jhsaa_transfer_batch():
        """Apply (or preview) a pasted batch of `pid, destination` lines as one
        offseason operation — the delegate-an-agent path. Every line gets a
        report row; nothing is ever silently dropped. Renders the transfers page
        directly (a multi-row report doesn't fit the flash-cookie pattern)."""
        from app import jhsaa as _jh
        import app.world as wd
        gender, label, u, g, group, _ = _jh_scope_args()
        text = request.form.get("batch", "")
        do_apply = request.form.get("do") == "apply"
        year = request.form.get("jh_year", type=int)
        if year is not None:
            year += wd.display_offset()     # forms speak displayed years
        pairs = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = [p.strip() for p in line.replace("\t", ",").split(",", 1)]
            if parts[0].lower() in ("pid", "player_id"):
                continue                       # a pasted CSV header
            pairs.append((parts[0], parts[1] if len(parts) > 1 else ""))
        if year and pairs:
            report = _jh.transfer_batch(pairs, year,
                                        wd.active_salt(DEFAULT_SEED), apply=do_apply)
            applied = do_apply and any(r["ok"] for r in report)
            if applied:
                reset_all()
            head = (f"Applied {sum(r['ok'] for r in report)} of {len(report)}"
                    if do_apply else
                    f"Preview: {sum(r['ok'] for r in report)} of {len(report)} valid")
        else:
            report, head = [], "Nothing to do — need an effective year and at least one line."
        return render_template("jhsaa_transfers.html", active="HS Transfers",
                               gender=gender, u=u, uni_label=label,
                               **{**_jh_transfer_extras(g, report=report,
                                                        batch_text="" if do_apply else text),
                                  "report_head": head, "batch_year": year})

    @app.route("/editor/jhsaa-transfer-bulk", methods=["POST"])
    def editor_jhsaa_transfer_bulk():
        """The select-and-submit half of the bulk workflow: the Lineup Lab, the
        Mismatch board and the Candidates tab post their CHECKED rows here (the
        fall portal's external-form idiom), optionally with one shared
        destination. It APPLIES nothing — it lands on the Batch tab prefilled
        (previewed when a destination was chosen), and the owner applies there."""
        from app import jhsaa as _jh
        import app.world as wd
        gender, label, u, g, _group, _ = _jh_scope_args()
        # ‼️ A POST has no query string — read the gender off the form, never
        # the scope (`editor_jhsaa_family`'s documented trap).
        g = request.form.get("g") or g
        if g not in ("boys", "girls"):
            g = "boys"
        dest = (request.form.get("bulk_dest") or "").strip()
        lines, pairs = [], []
        # Each checkbox value is "pid|display note" — the note becomes the batch
        # comment line so the pasted slate stays readable when editing by hand.
        for raw in request.form.getlist("pids"):
            pid, _, note = raw.partition("|")
            pid = pid.strip()
            if not pid:
                continue
            if note.strip():
                lines.append(f"# {note.strip()}")
            lines.append(f"{pid}, {dest}")
            pairs.append((pid, dest))
        w = wd.load_world(DEFAULT_SEED)
        season_year = wd.jhsaa_latest_season_year(w["id"], g) if w else None
        year = (season_year + 1) if season_year else None
        if pairs and dest and year:
            report = _jh.transfer_batch(pairs, year, wd.active_salt(DEFAULT_SEED))
            head = (f"Preview: {sum(r['ok'] for r in report)} of {len(report)} "
                    f"valid — Apply from this tab when it reads right.")
        elif pairs:
            report = []
            head = (f"{len(pairs)} player{'s' if len(pairs) != 1 else ''} queued — "
                    f"fill in each destination, then Preview.")
        else:
            report, head = [], "Nothing was checked."
        return render_template("jhsaa_transfers.html", active="HS Transfers",
                               gender=gender, u=u, uni_label=label,
                               **{**_jh_transfer_extras(g, report=report,
                                                        batch_text="\n".join(lines)),
                                  "report_head": head, "batch_year": year})

    def _jhsaa_lab_mode() -> bool:
        """Gate for the standalone JHSAA lab surface (see
        docs/PLAN-jhsaa-standalone-lab-mode.md). Set ONLY on a process launched
        against the dedicated canonical database (`scripts/jhsaa_lab_server.sh`) —
        never on the real save's process. `/jhsaa-lab*` 404s unless this is set,
        so the destructive "generate" action can never reach a real save even if
        this code ships to every instance."""
        return bool(os.environ.get("JHSAA_LAB_MODE"))

    # A full JHSAA season is genuinely slow to simulate from a cold cache
    # (~600 programs × both genders, double round-robin + showcases + the full
    # postseason recovery ladder — measured ~10 minutes). In the normal app
    # this is invisible because `jhsaa.run_season` is memoised and the boot-time
    # `warm_caches()` thread (see above) primes that exact cache entry off the
    # request path before anyone clicks "Advance" — so the real click is a cache
    # hit. The lab has no such warm-up (a fresh process, an empty cache), so it
    # pays the full cost — and running that synchronously on the request thread
    # left the button looking hung for 10 minutes with zero feedback. Fixed the
    # same way `warm_caches` is: off the request thread, in a daemon thread,
    # with a status the page polls instead of a blocked POST.
    _jhsaa_lab_job = {"running": False, "kind": None, "started": None, "error": None}
    _jhsaa_lab_job_lock = __import__("threading").Lock()

    def _jhsaa_lab_run_job(kind, fn):
        import threading, time
        with _jhsaa_lab_job_lock:
            if _jhsaa_lab_job["running"]:
                return False
            _jhsaa_lab_job.update(running=True, kind=kind, started=time.time(), error=None)

        def _work():
            try:
                fn()
            except Exception as e:
                _jhsaa_lab_job["error"] = str(e)
            finally:
                with _jhsaa_lab_job_lock:
                    _jhsaa_lab_job["running"] = False

        threading.Thread(target=_work, name="jhsaa-lab-job", daemon=True).start()
        return True

    @app.route("/jhsaa-lab")
    def jhsaa_lab():
        """A standalone JHSAA season generator, decoupled from the college/pro
        sim: click to produce a brand-new, full-fidelity, both-gender season in
        THIS process's canonical lab database, browsable at the ordinary /jhsaa
        pages and exportable via the ordinary /research/export page — neither
        needs any change, since this process's DEFAULT_SEED world IS the lab
        season once one exists."""
        if not _jhsaa_lab_mode():
            abort(404)
        w = wd.load_world(wd.DEFAULT_SEED)
        season_year = wd.jhsaa_season_year(w) if w else None
        # `world["year"] + 1` — every lab year from 0 up through the current one
        # has an archived season (advance never skips a year), so this is the
        # count of seasons on record without a second query.
        years_archived = (w["year"] + 1) if w else 0
        import time as _time
        job = dict(_jhsaa_lab_job)
        elapsed = int(_time.time() - job["started"]) if job["running"] and job["started"] else None
        from app import jhsaa_reclass as _rc
        _w = wd.load_world(wd.DEFAULT_SEED)
        reclass_pending = bool(_w and _rc.pending(_w["id"]))
        from app import jhsaa_portal as _jp
        portal_pending = bool(_w and _jp.pending(_w["id"]))
        return render_template("jhsaa_lab.html", active="Tools",
                               portal_pending=portal_pending,
                               exists=bool(w), season_year=season_year,
                               years_archived=years_archived, db_path=str(wd.WORLD_DB),
                               job_running=job["running"], job_kind=job["kind"],
                               job_elapsed=elapsed, job_error=job["error"],
                               reclass_pending=reclass_pending)

    @app.route("/jhsaa-lab/generate", methods=["POST"])
    def jhsaa_lab_generate():
        """Reset this canonical lab database's world and simulate a brand-new,
        independent JHSAA season for both genders — no college universe built
        (`skip_college=True`). `world.reset` + `get_or_create_jhsaa_only` never
        runs anywhere but a lab-mode process (gated above), and a lab process's
        database is never the real save's. Use this to start a FRESH multi-year
        run (a new salt = a whole new set of programs/cohorts); use
        `/jhsaa-lab/advance` to continue the current one. Runs in a background
        thread (see `_jhsaa_lab_run_job` above) — this can take ~10 minutes from
        a cold cache, and the page polls for completion instead of blocking."""
        if not _jhsaa_lab_mode():
            abort(404)
        salt = (request.form.get("salt") or "").strip() or None

        def _do():
            wd.reset(wd.DEFAULT_SEED)
            w = wd.get_or_create_jhsaa_only(wd.DEFAULT_SEED, salt=salt)
            wd.run_jhsaa(wd.DEFAULT_SEED, w)
        _jhsaa_lab_run_job("generate", _do)
        return redirect(url_for("jhsaa_lab"))

    @app.route("/jhsaa-lab/advance", methods=["POST"])
    def jhsaa_lab_advance():
        """Advance the CURRENT lab world forward N years, simulating and
        archiving one JHSAA season per year — the same cohorts age up,
        graduate, and get replaced by new freshmen (`world.advance_jhsaa_lab`),
        so this is how you build a real multi-year history to analyze instead
        of N disconnected one-off seasons. `years` is capped so a fat-fingered
        request can't turn into an unbounded loop. Runs in a background thread,
        same as generate — expect roughly one JHSAA-rung's worth of time
        (~10 minutes cold) PER YEAR requested."""
        if not _jhsaa_lab_mode():
            abort(404)
        if not wd.load_world(wd.DEFAULT_SEED):
            return redirect(url_for("jhsaa_lab"))
        try:
            years = max(1, min(50, int(request.form.get("years", "1"))))
        except ValueError:
            years = 1

        def _do():
            for _ in range(years):
                wd.advance_jhsaa_lab(wd.DEFAULT_SEED)
        _jhsaa_lab_run_job("advance", _do)
        return redirect(url_for("jhsaa_lab"))

    @app.route("/jhsaa/rankings")
    def jhsaa_rankings():
        """A whole classification, ranked on TOSS — the hub's rail panel showed the
        first twelve of a list that already runs to every program in the class.

        `sort`/`dir` re-order the DISPLAY only — the archived TOSS rank in the `#`
        column never moves, whatever the table is sorted by (see `jhsaa_rankings_view`).
        """
        gender, label, u, g, group, year = _jh_scope_args()
        sort = request.args.get("sort") or None
        dir_ = request.args.get("dir", "desc")
        view = jhsaa_rankings_view(DEFAULT_SEED, g, group, year, sort=sort, dir=dir_)
        # The last six seasons beside each program (density pass, 2026-12): how
        # deep each went, one query for the whole class.
        trends, trend_n = {}, 0
        w = wd.load_world(DEFAULT_SEED)
        if w and view.get("ready"):
            ys = [y for y in wd.jhsaa_years(w["id"], g) if y <= view["scope"]["year"]][:6][::-1]
            rows = wd.jhsaa_rows_for_years(w["id"], g, ys)
            trends = {r["school"]: _jh_trend(rows.get(r["school"], {}), ys) for r in view["rows"]}
            trend_n = len(ys)
        return render_template("jhsaa_rankings.html", active="High School", view=view,
                               trends=trends, trend_n=trend_n,
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/computer-ratings")
    def jhsaa_computer():
        """The computer-ratings layer (owner spec 2026-09): nine independent
        systems plus the composite, per classification, every season — read
        back off the archive, never refit on request."""
        gender, label, u, g, group, year = _jh_scope_args()
        sort = request.args.get("sort") or None
        dir_ = request.args.get("dir", "asc")
        view = jhsaa_computer_ratings_view(DEFAULT_SEED, g, group, year,
                                           sort=sort, dir=dir_)
        return render_template("jhsaa_computer.html", active="High School",
                               view=view, gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/committee")
    def jhsaa_committee():
        """The at-large committee tracking page — 48-team groups only (7A and
        Group 1): composite table with Borda and Status, and the five ballots
        side by side."""
        gender, label, u, g, group, year = _jh_scope_args()
        view = jhsaa_committee_view(DEFAULT_SEED, g, group, year)
        return render_template("jhsaa_committee.html", active="High School",
                               view=view, gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/coefficient")
    def jhsaa_coefficient():
        """The Program Coefficient — a class-scoped, nine-season strength ranking
        built from road and State results only (`app/jhsaa_coefficient.py`)."""
        gender, label, u, g, group, year = _jh_scope_args()
        view = jhsaa_coefficient_view(DEFAULT_SEED, g, group, year)
        return render_template("jhsaa_coefficient.html", active="High School",
                               view=view, gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/honors")
    def jhsaa_honors():
        """The classification's postseason awards — POY, the All-State teams and
        every district's All-District team, archived season by season."""
        gender, label, u, g, group, year = _jh_scope_args()
        view = jhsaa_honors_view(DEFAULT_SEED, g, group, year)
        if view.get("coy_pending"):
            # A season archived before Coach of the Year existed is awarded once,
            # in the background (it rebuilds that season's rosters for the
            # preseason strengths — too slow for the request thread).
            from app import jhsaa_coy as coy
            wid, yr = view["world_id"], view["year"]
            job = _jh_deferred(("coy", wid, yr, g),
                               lambda: coy.select_season(wid, yr, g,
                                                         wd.active_salt(DEFAULT_SEED)),
                               wait=0.2)
            if job is not None:
                _jh_job_pop(("coy", wid, yr, g))
                view = jhsaa_honors_view(DEFAULT_SEED, g, group, year)
        return render_template("jhsaa_honors.html", active="High School", view=view,
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/districts")
    def jhsaa_districts():
        gender, label, u, g, group, year = _jh_scope_args()
        view = jhsaa_districts_view(DEFAULT_SEED, g, group, year)
        return render_template("jhsaa_districts.html", active="High School", view=view,
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/district/<group>/<district>")
    def jhsaa_district(group, district):
        """A district is keyed by (CLASSIFICATION, name): the JHSAA reuses its
        geographic district names at every level, so "Halbrook Basin District" is five
        different leagues. Keying on the name alone serves the wrong one."""
        gender, label, u, g, _grp, year = _jh_scope_args()
        view = jhsaa_district_view(DEFAULT_SEED, g, group, district, year)
        if not view.get("found"):
            abort(404)
        return render_template("jhsaa_district.html", active="High School", view=view,
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/district-jv/<group>/<district>")
    def jhsaa_district_jv(group, district):
        """One district's JV individual qualifying bracket — singles by default,
        doubles from the switcher on the page.

        Reached from that district's own standings page and nowhere else (owner,
        2026-08): the association has 95 districts, so an index of them would be
        a dropdown nobody can scroll, and hanging them off the statewide draw
        would clutter it with brackets that page is not about. You are already
        looking at the district when you want its qualifier.

        Keyed (CLASSIFICATION, name) like every other district route — the same
        district name exists in five classes."""
        gender, label, u, g, _grp, year = _jh_scope_args()
        view = jhsaa_district_jv_view(DEFAULT_SEED, g, group, district,
                                      request.args.get("flight"), year)
        return render_template("jhsaa_district_jv.html", active="High School",
                               view=view, gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/school/<school>")
    @app.route("/jhsaa/school/<school>/<int:year>")
    def jhsaa_school(school, year=None):
        """A program page. With `year` it is that ARCHIVED season — the schedule, the
        roster that played it and the standing it finished in — so a season row in the
        program history is a link into the season itself."""
        gender, label, u, g, _group, qyear = _jh_scope_args()
        # The program HQ's internal destination (owner rule 2026-09): one program,
        # a handful of clearly separated views — Overview is the light landing
        # ("what is happening with this program now"), the archives one click away.
        # A query arg, not a route, so `jh_scope_url` carries it: switching gender
        # or season keeps you on the view you were reading. Resolved BEFORE the
        # view is built: the view only computes what the tab renders.
        hq = request.args.get("view", "overview")
        if hq not in ("overview", "team", "season", "history", "honors", "records",
                      "staff", "alumni"):
            hq = "overview"
        view = jhsaa_school_view(DEFAULT_SEED, g, school,
                                 year if year is not None else qyear, hq=hq,
                                 page=request.args.get("page", 1, type=int) or 1)
        if not view.get("found"):
            abort(404)
        return render_template("jhsaa_school.html", active="High School", view=view,
                               gender=gender, u=u, uni_label=label, hq=hq)

    @app.route("/jhsaa/coach/<coach_id>")
    def jhsaa_coach(coach_id):
        """One JHSAA coach — imprinted grades (visible, unlike a player's), the
        seat they hold, and every season they have coached."""
        from app import jhsaa_coaches as jc
        gender, label, u, g, group, year = _jh_scope_args()
        w = wd.get_or_create(DEFAULT_SEED)
        jc.ensure_seated(w["id"], wd.jhsaa_season_year(w), wd.active_salt(DEFAULT_SEED))
        view = jc.coach_view(w["id"], coach_id, wd.jhsaa_season_year(w))
        if view is None:
            abort(404)
        from app import jhsaa as _jhm
        schools = sorted(s.name for s in _jhm.load_schools(view["gender"]))
        return render_template("jhsaa_coach.html", active="High School", view=view,
                               # the REQUESTED class and season, or the header
                               # marks the first class and the latest year and every
                               # scope link it builds drops an archived selection
                               scope_view=jhsaa_scope_view(DEFAULT_SEED, view["gender"],
                                                           group, year),
                               gender=gender, u=u, uni_label=label, schools=schools,
                               grade_attrs=jc.GRADE_LABELS,
                               msg=request.cookies.get("jh_coach_result", ""))

    @app.route("/jhsaa/coaches")
    def jhsaa_coaches():
        """Every program's head coach — the way into any coach's page, where the
        editor lives (owner report 2026-09: "it's unclear where you put the coach
        editor"). Seats every staff first if this save has none yet."""
        from app import jhsaa_coaches as jc
        gender, label, u, g, group, year = _jh_scope_args()
        w = wd.get_or_create(DEFAULT_SEED)
        sy = wd.jhsaa_season_year(w)
        jc.ensure_seated(w["id"], sy, wd.active_salt(DEFAULT_SEED))
        rows = jc.directory(w["id"], g)
        # One page of the directory at a time (owner brief 2027-01): the whole
        # association was one 875-row table, 50,000px tall in the desktop
        # window. Search, tier and class narrow it HERE, so a search still
        # reaches every program, and each view has its own address for Back.
        total = len(rows)
        q = (request.args.get("q", "") or "").strip().lower()
        tier = request.args.get("tier", "")
        cls = request.args.get("cls", "")
        if q:
            terms = q.split()
            rows = [r for r in rows
                    if all(t in f"{r['school']} {r['head'].name}".lower() for t in terms)]
        if tier:
            rows = [r for r in rows if r["head"].tier == tier]
        if cls:
            rows = [r for r in rows if r["group"] == cls]
        pg = paginate(rows, request.args.get("page", 1))
        return render_template("jhsaa_coaches.html", active="High School", rows=pg.items,
                               p=pg, total=total, q=request.args.get("q", "") or "",
                               tier=tier, cls=cls,
                               view=jhsaa_scope_view(DEFAULT_SEED, g, group, year),
                               gender=gender, u=u, uni_label=label,
                               tiers=[b[0] for b in jc.BANDS],
                               free=len(jc.free_pool(w["id"])))

    # ------------------------------------------------ the density pass (2026-12) --
    # Owner, 2026-12: the game "lacks information density, has too much clicking
    # relative to what decisions need to be made". Three surfaces answer it here:
    # the DESK (every open decision on one page, the action beside it), HOVER CARDS
    # (a school, player or coach summarised where its link is, so reading a list
    # does not mean opening twenty pages) and the PALETTE (Cmd+K to any program,
    # coach or player). See docs/AAR-jhsaa-density-pass.md.

    def _jh_card_cached(key: tuple, fn):
        """A small memo for the card fragments and search lists. Compute into a
        LOCAL, publish, return the local (CLAUDE.md, threaded-cache rule 1);
        bounded; keyed on the world and the newest season or week, and cleared
        by `reset_all()` (it lives in `state._CARD_MEMO`)."""
        import time
        from app.web import state as _st
        hit = _st._CARD_MEMO.get(key)
        if hit is not None and time.time() - hit[0] < 600:
            return hit[1]
        val = fn()
        with _st._CARD_LOCK:
            if len(_st._CARD_MEMO) > 400:
                _st._CARD_MEMO.clear()
            _st._CARD_MEMO[key] = (time.time(), val)
        return val

    def _jh_last_seasons(wid: int, g: str, n: int = 6) -> list[int]:
        """The newest `n` archived world-years, oldest first (a line reads left to
        right in time)."""
        return list(reversed(wd.jhsaa_years(wid, g)[:n]))

    def _jh_trend(rows_by_year: dict, years: list[int]) -> list[dict]:
        """One point per season for the inline graphics: win share, finish and
        class rank. A season the program did not play is an empty point, so every
        line on a page spans the same seasons."""
        out = []
        for y in years:
            r = rows_by_year.get(y)
            if not r:
                out.append({"year": y, "played": False})
                continue
            w_, l_ = r.get("wins") or 0, r.get("losses") or 0
            out.append({"year": y, "played": True, "season_year": r.get("season_year"),
                        "record": r.get("record") or f"{w_}-{l_}",
                        "pct": (w_ / (w_ + l_)) if (w_ + l_) else 0.0,
                        "rank": r.get("state_rank") or 0,
                        "finish": r.get("toc_finish") or r.get("state_finish") or "",
                        "made_state": bool(r.get("made_state")),
                        "champion": bool(r.get("champion")),
                        "district_title": bool(r.get("district_title"))})
        return out

    @app.route("/jhsaa/desk")
    def jhsaa_desk():
        """The DESK — every open decision with its action beside it (owner,
        2026-12). Coaching first, because it reads only the coaching tables and is
        instant; the transfer board is a census build and loads into its panel on
        its own (`/jhsaa/desk/transfers`), so the page never waits on it."""
        from app import jhsaa_coaches as jc
        from app import jhsaa as _jh
        gender, label, u, g, group, year = _jh_scope_args()
        w = wd.get_or_create(DEFAULT_SEED)
        sy = wd.jhsaa_season_year(w)
        jc.ensure_seated(w["id"], sy, wd.active_salt(DEFAULT_SEED))
        # Classification -> district (app/AGENTS.md): both decision lists are
        # scoped before they are capped. Hire candidates stay statewide, because
        # the coaching market is (owner rule 2026-09).
        districts = sorted({s.district for s in _jh.load_schools(g) if s.group == group})
        district = request.args.get("district") or ""
        if district not in districts:
            district = ""
        outlook = jc.market_outlook(w["id"], sy, limit=40, gender=g, group=group,
                                    district=district or None)
        market = jc.market_outlook(w["id"], sy, limit=40, gender=g)
        years = _jh_last_seasons(w["id"], g, 5)
        rows = wd.jhsaa_rows_for_years(w["id"], g, years)
        for k in ("open_heads", "retirements", "promotions"):
            for r in outlook.get(k, []):
                r["trend"] = _jh_trend(rows.get(r["school"], {}), years)
        cands = ([{"coach_id": r["coach_id"], "name": r["name"],
                   "note": f"Head at {r['school']} ({r['classification']}) · {r['note']}"}
                  for r in market.get("promotions", [])]
                 + [{"coach_id": r["coach_id"], "name": r["name"],
                     "note": f"Assistant at {r['school']} ({r['classification']})"}
                    for r in market.get("head_ready", [])]
                 + [{"coach_id": c.coach_id, "name": c.name, "note": "Free agent"}
                    for c in jc.free_pool(w["id"])[:40]])
        return render_template("jhsaa_desk.html", active="High School",
                               view=jhsaa_scope_view(DEFAULT_SEED, g, group, year),
                               outlook=outlook, cands=cands, prop=jc.pending_cycle(w["id"]),
                               group=group, districts=districts, district=district,
                               trend_years=[wd.BASE_YEAR + y + 1 for y in years],
                               gender=gender, u=u, uni_label=label, g=g,
                               schools=sorted(s.name for s in _jh.load_schools(g)),
                               msg=request.cookies.get("jh_coach_result", ""))

    @app.route("/jhsaa/desk/transfers")
    def jhsaa_desk_transfers():
        """The desk's transfer panel, as a FRAGMENT. 202 while the census builds
        (the panel polls); then the mismatch board's best rows, each with its own
        destination box and a slot preview, sent as ONE batch to the transfers
        page's Preview."""
        from app.web import state as _state
        from app import jhsaa as _jh
        gender, label, u, g, group, year = _jh_scope_args()
        key = ("census", g)
        job = _jh_deferred(key, lambda: _state._jhsaa_all_players(DEFAULT_SEED, g), wait=0.3)
        if job is None:
            return Response('<p class="jh-desk-wait" data-desk-retry>Building the player '
                            'census. This panel fills itself in.</p>', status=202)
        _jh_job_pop(key)
        grade = request.args.get("grade", "All")
        district = request.args.get("district") or ""
        res = jhsaa_misapplied_players(DEFAULT_SEED, g, group=group,
                                       sort=request.args.get("sort", "gap"), grade=grade)
        rows = res["rows"]
        if district:
            in_d = {s.name for s in _jh.load_schools(g)
                    if s.group == group and s.district == district}
            rows = [r for r in rows if r["school"] in in_d]
        w = wd.load_world(DEFAULT_SEED)
        sy = wd.jhsaa_latest_season_year(w["id"], g) if w else None
        return render_template("_jhsaa_desk_transfers.html", rows=rows[:80],
                               total=len(rows), u=u, g=g, grade=grade,
                               group=group, district=district,
                               grades=res["grades"], next_year=(sy + 1) if sy else None,
                               schools=sorted(s.name for s in _jh.load_schools(g)))

    @app.route("/jhsaa/desk/slot")
    def jhsaa_desk_slot():
        """Where a player would stand on a destination's ladder — the preview
        beside a transfer row (owner list item 5: see the result before you
        commit). A RANK, never a rating: the census orders the destination's
        roster and the player is placed into it."""
        from app.web import state as _state
        g = request.args.get("g", "boys")
        pid, dest = request.args.get("pid", ""), request.args.get("dest", "").strip()
        census = _state._JH_CENSUS_CACHE.get(_state._jhsaa_census_key(DEFAULT_SEED, g))
        if not census or not dest:
            return ""
        me = next((r for r in census if r["pid"] == pid), None)
        roster = sorted((r for r in census if r["school"] == dest and r["pid"] != pid),
                        key=lambda r: -r["ovr"])
        if me is None:
            return ""
        # Every query- or data-derived value is escaped: the preview lands in
        # the page through innerHTML (owner review 2026-12).
        from markupsafe import escape as _esc
        if not roster:
            return f'<span class="jh-slot bad">No {_esc(g)} program named {_esc(dest)}</span>'
        rank = 1 + sum(1 for r in roster if r["ovr"] > me["ovr"])
        above = roster[rank - 2]["name"] if rank > 1 else ""
        below = roster[rank - 1]["name"] if rank - 1 < len(roster) else ""
        txt = f"No. {rank} of {len(roster) + 1} at {_esc(dest)}"
        if above or below:
            txt += " · between " + " and ".join(str(_esc(x)) for x in (above, below) if x)
        return f'<span class="jh-slot{" good" if rank <= 3 else ""}">{txt}</span>'

    @app.route("/jhsaa/card/school/<school>")
    def jhsaa_card_school(school):
        """A program summarised for a hover card or the compare tray."""
        from app import jhsaa as _jh
        _gender, _label, u, g, _group, _year = _jh_scope_args()
        w = wd.load_world(DEFAULT_SEED)
        if not w:
            abort(404)

        def build():
            sc = _jh.former_school(school, g)
            if sc is None:
                return None
            seasons = wd.jhsaa_school_seasons(w["id"], g, school)
            by_year = {r["year"]: r for r in seasons}
            years = _jh_last_seasons(w["id"], g, 8)
            return {"sc": sc, "mark": _jh.mark(sc, 30), "now": seasons[0] if seasons else None,
                    "trend": _jh_trend(by_year, years),
                    "titles": sum(1 for r in seasons if r.get("champion")),
                    "trips": sum(1 for r in seasons if r.get("made_state")),
                    "seasons": len(seasons)}
        card = _jh_card_cached(("school", w["id"], g, school, tuple(wd.jhsaa_years(w["id"], g)[:1])), build)
        if card is None:
            abort(404)
        return render_template("_jhsaa_card.html", kind="school", c=card, u=u, g=g, school=school)

    @app.route("/jhsaa/card/player/<school>/<pid>")
    def jhsaa_card_player(school, pid):
        _gender, _label, u, g, _group, _year = _jh_scope_args()
        w = wd.load_world(DEFAULT_SEED)
        card = _jh_card_cached(("player", w["id"] if w else 0, g, school, pid,
                                tuple(wd.jhsaa_years(w["id"], g)[:1]) if w else ()),
                               lambda: jhsaa_player_view(DEFAULT_SEED, g, school, pid))
        if not card or not card.get("found"):
            abort(404)
        return render_template("_jhsaa_card.html", kind="player", c=card, u=u, g=g,
                               school=school, pid=pid)

    @app.route("/jhsaa/card/coach/<coach_id>")
    def jhsaa_card_coach(coach_id):
        from app import jhsaa_coaches as jc
        _gender, _label, u, g, _group, _year = _jh_scope_args()
        w = wd.get_or_create(DEFAULT_SEED)
        card = _jh_card_cached(("coach", w["id"], coach_id, tuple(wd.jhsaa_years(w["id"], g)[:1])),
                               lambda: jc.coach_view(w["id"], coach_id, wd.jhsaa_season_year(w)))
        if card is None:
            abort(404)
        return render_template("_jhsaa_card.html", kind="coach", c=card, u=u, g=g,
                               coach_id=coach_id)

    @app.route("/jhsaa/palette")
    def jhsaa_palette():
        """Cmd+K. Programs and coaches always; players when the census for this
        sport is warm (it is a full-gender build, and a keystroke must never start
        one on the one gthread)."""
        from app import jhsaa as _jh
        from app.web import state as _state
        _gender, _label, u, g, _group, _year = _jh_scope_args()
        q = (request.args.get("q") or "").strip().lower()
        if len(q) < 2:
            return jsonify({"items": []})
        items = []
        for s_ in _jh.load_schools(g):
            if q in s_.name.lower() or q in (s_.city or "").lower():
                items.append({"kind": "Program", "label": s_.name,
                              "sub": f"{s_.group} · {s_.city}",
                              "url": url_for("jhsaa_school", school=s_.name, u=u, g=g),
                              "card": url_for("jhsaa_card_school", school=s_.name, u=u, g=g)})
        census = _state._JH_CENSUS_CACHE.get(_state._jhsaa_census_key(DEFAULT_SEED, g))
        for r in census or []:
            if q in r["name"].lower():
                items.append({"kind": "Player", "label": r["name"],
                              "sub": f"{r['school']} · grade {r['grade']}",
                              "url": url_for("jhsaa_player", school=r["school"], pid=r["pid"], u=u, g=g),
                              "card": url_for("jhsaa_card_player", school=r["school"], pid=r["pid"], u=u, g=g)})
                if len(items) > 60:
                    break
        try:
            from app import jhsaa_coaches as jc
            w = wd.load_world(DEFAULT_SEED)
            heads = _jh_card_cached(("coachdir", w["id"], g, tuple(wd.jhsaa_years(w["id"], g)[:1])),
                                    lambda: [(r["head"].coach_id, r["head"].name, r["school"])
                                             for r in jc.directory(w["id"], g)
                                             if r.get("head") is not None]) if w else []
            for cid, name, school_ in heads:
                if q in name.lower():
                    items.append({"kind": "Coach", "label": name, "sub": f"Head coach · {school_}",
                                  "url": url_for("jhsaa_coach", coach_id=cid, u=u, g=g),
                                  "card": url_for("jhsaa_card_coach", coach_id=cid, u=u, g=g)})
        except Exception:
            logging.getLogger(__name__).exception("palette coach search")
        items.sort(key=lambda it: (not it["label"].lower().startswith(q), it["kind"], it["label"]))
        return jsonify({"items": items[:30], "players": census is not None})

    @app.route("/jhsaa/coaches/carousel")
    def jhsaa_coach_carousel():
        """The coaching carousel — a BUTTON, never a rung (owner rule 2026-09).
        Run a cycle, veto any line, commit. Nothing moves until you do."""
        from app import jhsaa_coaches as jc
        gender, label, u, g, group, year = _jh_scope_args()
        w = wd.get_or_create(DEFAULT_SEED)
        jc.ensure_seated(w["id"], wd.jhsaa_season_year(w), wd.active_salt(DEFAULT_SEED))
        prop = jc.pending_cycle(w["id"])
        sy = wd.jhsaa_season_year(w)
        return render_template("jhsaa_coach_carousel.html", active="High School",
                               view=jhsaa_scope_view(DEFAULT_SEED, g, group, year),
                               prop=prop, pool=jc.free_pool(w["id"])[:60],
                               # The market before a cycle: open head jobs, likely
                               # openings, promotion candidates, head-ready
                               # assistants (owner rule 2026-10). A read only.
                               outlook=jc.market_outlook(w["id"], sy, gender=g),
                               churn=jc.churn_config(),
                               kinds={"retire": "Retires", "fire": "Let go",
                                      "leave": "Leaves",
                                      "promote": "Promoted", "move": "Moves",
                                      "hired_away": "Hired away", "hire": "Hired",
                                      "alumnus": "Alumnus returns", "new": "New coach"},
                               gender=gender, u=u, uni_label=label,
                               msg=request.cookies.get("jh_coach_result", ""))

    @app.route("/jhsaa/coaches/carousel", methods=["POST"])
    def jhsaa_coach_carousel_post():
        from app import jhsaa_coaches as jc
        _gender, _label, u, g, _group, _year = _jh_scope_args()
        w = wd.get_or_create(DEFAULT_SEED)
        do = request.form.get("do", "")
        msg = ""
        try:
            if do == "run":
                # ‼️ ONE GENDER PER CLICK (owner report 2026-10): the market on
                # screen. Girls' and boys' coaches never compete for a seat, and
                # running both doubled a request that already held the one
                # gthread for the whole association's market.
                run_g = request.form.get("g") or g
                prop = jc.propose_cycle(w["id"], wd.jhsaa_season_year(w),
                                       wd.active_salt(DEFAULT_SEED), genders=(run_g,))
                n = sum(1 for ln in prop["lines"] if ln["gender"] == run_g)
                msg = f"{n} proposed {run_g} changes."
            elif do in ("save", "commit"):
                jc.set_vetoes(w["id"], {int(x) for x in request.form.getlist("veto")})
                if do == "commit":
                    msg = f"Committed {jc.commit_cycle(w['id'])} changes."
                else:
                    msg = "Vetoes saved."
            elif do == "dismiss":
                jc.dismiss_cycle(w["id"])
                msg = "Cycle dismissed."
            elif do == "churn":
                jc.set_churn_config({
                    "enabled": "1" if request.form.get("enabled") else "0",
                    "scale": float(request.form.get("scale") or 1.0)})
                msg = "Turnover settings saved."
        except jc.StaffError as e:
            msg = str(e)
        resp = redirect(url_for("jhsaa_coach_carousel", u=u, g=g))
        resp.set_cookie("jh_coach_result", msg, max_age=30, samesite="Lax")
        return resp

    @app.route("/editor/jhsaa-coach", methods=["POST"])
    def editor_jhsaa_coach():
        """The owner's staff moves: hire a former player, move or retire a coach,
        set the JV-head label, edit a rating. Nothing moves on its own (owner rule).
        Gender comes off the FORM — a POST has no query string (the family lesson)."""
        from app import jhsaa as _jh
        from app import jhsaa_coaches as jc
        _gender, _label, u, g, _group, _year = _jh_scope_args()
        g = request.form.get("g") or g
        w = wd.get_or_create(DEFAULT_SEED)
        sy = wd.jhsaa_season_year(w)
        do = request.form.get("do", "")
        coach_id = request.form.get("coach_id", "")
        back_pid = request.form.get("jh_pid", "")
        back_school = request.form.get("jh_player_school", "")
        msg = ""
        try:
            target = request.form.get("jh_school", "").strip()
            ident = None
            if do in ("hire", "move", "jvhead"):
                sc = next((s for s in _jh.load_schools(g) if s.name == target), None)
                if sc is None:
                    raise jc.StaffError(f'No {g} program named "{target}".')
                ident = sc.ident
            if do == "hire":
                slot = jc.resolve_slot(w["id"], ident, g, request.form.get("slot", "asst"))
                c = jc.appoint_former_player(w["id"], back_pid, ident, g, slot, sy)
                coach_id, msg = c.coach_id, f"{c.name} hired at {target}."
            elif do == "move":
                slot = jc.resolve_slot(w["id"], ident, g, request.form.get("slot", "asst"))
                jc.move_coach(w["id"], coach_id, ident, g, slot, sy)
                msg = f"Moved to {target}."
            elif do == "retire":
                jc.retire_coach(w["id"], coach_id, sy)
                msg = "Retired."
            elif do == "jvhead":
                jc.set_jv_head(w["id"], ident, g, request.form.get("slot", ""))
                msg = "JV head set."
            elif do == "grade":
                jc.set_grade(w["id"], coach_id, request.form.get("attr", ""),
                             request.form.get("grade", type=float) or 50.0)
                msg = "Rating saved."
            else:
                raise jc.StaffError("Unknown action.")
        except jc.StaffError as e:
            msg = str(e)
        if do == "hire" and not coach_id:
            resp = redirect(url_for("jhsaa_player", school=back_school, pid=back_pid,
                                    u=u, g=g))
        elif (request.form.get("next") or "").startswith("/jhsaa/desk"):
            # The desk acts in place: a hire or retirement made there returns to it.
            resp = redirect(request.form["next"])
        else:
            resp = redirect(url_for("jhsaa_coach", coach_id=coach_id, u=u, g=g))
        resp.set_cookie("jh_coach_result", msg, max_age=30, samesite="Lax")
        return resp

    @app.route("/jhsaa/dual/<int:dual_id>")
    def jhsaa_dual(dual_id):
        gender, label, u, g, _group, _qyear = _jh_scope_args()
        d = jhsaa_dual_view(dual_id)
        if not d:
            abort(404)
        for m in d["meetings"]:
            m["url"] = url_for("jhsaa_dual", dual_id=m["id"], u=u)
        return render_template("jhsaa_dual.html", active="High School", d=d,
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/player/<school>/<pid>")
    def jhsaa_player(school, pid):
        """One player's four high-school years. Keyed by pid at their school, which is
        stable across all of them — the continuity the section exists for."""
        from app import jhsaa as _jh
        gender, label, u, g, _group, _year = _jh_scope_args()
        view = jhsaa_player_view(DEFAULT_SEED, g, school, pid)
        if not view.get("found"):
            abort(404)
        # The Transfer form's "Move to" field — a type-ahead over the real school
        # list (same pattern as the Programs editor's `jh-names` datalist), so a
        # transfer target is PICKED, never typed exact-and-hope.
        school_names = sorted(s.name for s in _jh.load_schools(g) if s.name != school)
        # HIRE AS COACH (owner spec 2026-09) — offered once the player has
        # graduated (the alumni index) or is a college graduate of this world.
        from app import jhsaa_coaches as _jc
        _w = wd.get_or_create(DEFAULT_SEED)
        hire_ok = bool(_jc.alumnus(_w["id"], pid) or _jc.college_graduate(_w["id"], pid))
        if not hire_ok and view.get("grad_year"):
            # Graduated before coaches existed (never indexed at archive time): a
            # senior of the newest archived season or earlier is an alumnus.
            _yrs = wd.jhsaa_years(_w["id"], g)
            _last = (wd.BASE_YEAR + _yrs[0] + 1) if _yrs else None
            if _last is not None and view["grad_year"] <= _last:
                _sc = _jh.former_school(school, g)
                if _sc is not None:
                    _jc.index_alumnus(_w["id"], {
                        "pid": pid, "gender": g, "ident": _sc.ident, "school": school,
                        "grad_year": view["grad_year"], "name": view.get("name", pid),
                        "style": view.get("style", ""), "trait": view.get("style_trait", ""),
                        "ovr": view.get("ovr")})
                    hire_ok = True
        hire_msg = request.cookies.get("jh_coach_result", "")
        # The Family block. `fam_school`/`fam_season` drive the PICKER — the roster
        # you choose the other member from — and default to this player's own team
        # and season, so a sibling on the same roster is two clicks. Naming another
        # school covers a cross-school tie; naming an older season covers a parent.
        # ‼️ A picker, never a search: no candidate scan exists and none may be added
        # (owner rule). A statewide type-ahead is not offered either — 31k players is
        # not a dropdown, so the roster is fetched one team at a time.
        fam_g = request.args.get("fam_g", g)
        fam_school = request.args.get("fam_school", school)
        fam_season = request.args.get("fam_season", type=int) or view["scope"]["season_year"]
        picker, picker_msg = [], ""
        fam_sc = next((s for s in _jh.load_schools(fam_g) if s.name == fam_school), None)
        if fam_sc is None:
            picker_msg = f'No {fam_g} program named "{fam_school}".'
        else:
            salt = wd.active_salt(DEFAULT_SEED)
            # ‼️ EXCLUDE WHO THIS PLAYER IS ALREADY TIED TO — not everyone in the
            # family. A relation belongs to a PAIR, so a member of the household this
            # player has no stated tie to is a perfectly good candidate: that is how
            # you say "and these two are siblings" inside a family of cousins. Only a
            # duplicate of an existing link is pointless, and `family_add` refuses it.
            fam_now = _jh.family_for(pid) or {}
            tied = {p for l in (fam_now.get("links") or ())
                    for p in (l.get("a"), l.get("b"))
                    if pid in (l.get("a"), l.get("b")) and p != pid}
            picker = [(p.pid, f"{p.name} · {p.grade}th")
                      for p in _jh.build_roster(fam_sc, fam_season, salt)
                      if p.pid != pid and p.pid not in tied]
            if not picker:
                picker_msg = (f"{fam_school} fielded nobody in {fam_season} who is not "
                              "already tied to this player." if tied else
                              f"{fam_school} fielded nobody in {fam_season}.")
        # GENERATED siblings (owner rule 2026-09) — derived from the roll, never
        # stored, resolved by the view from the season and school the card
        # itself resolved (former/renamed programs and graduates included).
        generated = view.get("generated") or []
        return render_template("jhsaa_player.html", active="High School", view=view,
                               gender=gender, u=u, uni_label=label,
                               school_names=school_names,
                               family=_jh.family_for(pid), generated=generated,
                               relations=_jh.FAMILY_RELATIONS,
                               fam_g=fam_g, fam_school=fam_school,
                               fam_season=fam_season, picker=picker,
                               picker_msg=picker_msg,
                               all_schools=sorted(s.name for s in _jh.load_schools(fam_g)),
                               hire_ok=hire_ok, hire_msg=hire_msg,
                               hire_schools=sorted(s.name for s in _jh.load_schools(g)))

    @app.route("/jhsaa/champions")
    def jhsaa_champions():
        gender, label, u, g, group, _year = _jh_scope_args()
        view = jhsaa_past_winners(DEFAULT_SEED, g, group,
                                  request.args.get("layout"))
        return render_template("jhsaa_champions.html", active="High School", view=view,
                               gender=gender, u=u, uni_label=label)

    @app.route("/jhsaa/individual-champions")
    def jhsaa_individual_champions():
        """Every individual state champion, season by season — the third page on the
        History sub-rail (owner, 2026-08), beside the team champions grid and the
        title board. Class-keyed off the scope bar, because this event crowns six
        titles per class per year rather than the team event's one."""
        gender, label, u, g, group, _year = _jh_scope_args()
        view = jhsaa_individual_winners(DEFAULT_SEED, g, group,
                                        request.args.get("flight"))
        return render_template("jhsaa_individual_champions.html",
                               active="High School", view=view,
                               gender=gender, u=u, uni_label=label)

    @app.route("/recruiting/team/<school>")
    def team_recruiting(school):
        division, gender, label, u = _universe(request)
        return render_template("team_recruiting.html", active="Recruiting",
                               cls=team_recruiting_class(gender, school), school=school,
                               u=u, uni_label=label)

    @app.route("/recruiting/signings")
    def signing_tracker_page():
        division, gender, label, u = _universe(request)
        year = request.args.get("year", type=int)   # world-year; past = archived class
        return render_template("signing_tracker.html", active="Recruiting",
                               trk=signing_tracker(gender, division, year=year),
                               gender=gender, u=u, uni_label=label)

    @app.route("/portal-rankings")
    def portal_rankings_page():
        _division, _g, label, u = _universe(request)
        pr = portal_class_rankings(gender=request.args.get("gender", "all"),
                                   division=request.args.get("div", "All"),
                                   year=request.args.get("year"))
        return render_template("portal_rankings.html", active="World", u=u, uni_label=label,
                               pr=pr, divisions=["All", "D1", "D2", "D3", "D4"],
                               genders=["all", "men", "women"])

    @app.route("/wire")
    def wire_page():
        """The Wire — every archived transfer, every season, filterable.

        Paginated in the route (the archive runs to thousands of moves over a decade),
        but the VIEW is computed unpaginated so the KPI strip and the season/conference
        dropdowns describe the whole filtered set rather than the page you're looking at."""
        _division, _g, label, u = _universe(request)
        v = wire_view(gender=request.args.get("gender", "all"),
                      division=request.args.get("div", "All"),
                      conf=request.args.get("conf", "All"),
                      kind=request.args.get("kind", "All"),
                      year=request.args.get("year", "all"),
                      sort=request.args.get("sort", "recent"),
                      q=request.args.get("q", ""))
        pg = paginate(v["rows"], request.args.get("page", 1))
        v = {**v, "rows": pg.items}
        return render_template("wire.html", active="World", u=u, uni_label=label,
                               v=v, p=pg, base_year=wd.display_base_year(),
                               divisions=["All", "D1", "D2", "D3", "D4"])

    @app.route("/recruiting/hub")
    def recruiting_hub_page():
        division, gender, label, u = _universe(request)
        rg = RECRUIT_GENDERS.get(gender, "male")
        grad_year = wd.recruiting_grad_year()   # the single active class — this year only
        return render_template("recruiting_hub.html", active="Recruiting",
                               hub=recruiting_hub(rg, grad_year), gender=gender,
                               grad_year=grad_year, u=u, uni_label=label,
                               grad_years=[grad_year])

    @app.route("/recruiting/economy")
    def recruit_economy_page():
        division, gender, label, u = _universe(request)
        return render_template("recruit_economy.html", active="Recruiting",
                               econ=recruit_economy_view(), gender=gender,
                               u=u, uni_label=label)

    # ---- Analytics Bureau: god-mode player intelligence (additive mod) ----
    @app.route("/intel")
    def intel_hub():
        division, gender, label, u = _universe(request)
        import app.scout_intel as si
        return render_template("intel_hub.html", active="Analytics Bureau",
                               ov=si.overview(gender), gender=gender, u=u, uni_label=label)

    @app.route("/intel/underplaced")
    def intel_underplaced():
        division, gender, label, u = _universe(request)
        import app.scout_intel as si
        from app import worldconfig
        div_f = request.args.get("div", "All")
        cls_f = request.args.get("class", "All")
        sort = request.args.get("sort", "gap")
        q = request.args.get("q", "")
        rows = si.underplaced_board(gender, division=div_f, class_year=cls_f, sort=sort, q=q)
        pg = paginate(rows, request.args.get("page", 1))
        return render_template("intel_underplaced.html", active="Analytics Bureau",
                               rows=pg.items, p=pg, total=len(rows), gender=gender,
                               div_f=div_f, cls_f=cls_f, sort=sort, q=q, u=u, uni_label=label,
                               divisions=["All", "D1", "D2", "D3", "D4"],
                               classes=["All", "Fr", "So", "Jr", "Sr"],
                               fit_up=worldconfig.fit_reach_up(),
                               fit_down=worldconfig.fit_reach_down())

    @app.route("/intel/underplaced/fit-band", methods=["POST"])
    def intel_underplaced_fit_band():
        from app import worldconfig
        worldconfig.set_fit_reach_up(request.form.get("fit_up", ""))
        worldconfig.set_fit_reach_down(request.form.get("fit_down", ""))
        args = {k: request.form.get(k) for k in ("sort", "div", "class", "q", "u")
                if request.form.get(k)}
        return redirect(url_for("intel_underplaced", **args))

    @app.route("/intel/teams")
    def intel_teams():
        division, gender, label, u = _universe(request)
        import app.scout_intel as si
        div_f = request.args.get("div", "All")
        if div_f not in ("All", "D1", "D2", "D3", "D4"):
            div_f = "All"
        confs = si.team_board_conferences(gender, div_f)
        conf_f = request.args.get("conf", "All")
        if conf_f not in confs:
            conf_f = "All"
        sort = request.args.get("sort", "card_ovr")
        direction = "asc" if request.args.get("dir") == "asc" else "desc"
        q = request.args.get("q", "")
        rows = si.team_board(gender, division=div_f, conf=conf_f, sort=sort,
                             direction=direction, q=q)
        pg = paginate(rows, request.args.get("page", 1))
        # Rosters only for the page on screen — embedding all ~1k teams' rosters
        # in one response would swamp the HTML for nothing.
        rosters = si.team_rosters(gender, [t["school"] for t in pg.items])
        return render_template("intel_teams.html", active="Analytics Bureau",
                               rows=pg.items, p=pg, total=len(rows), rosters=rosters,
                               gender=gender, div_f=div_f, conf_f=conf_f, confs=confs,
                               sort=sort, direction=direction, q=q, u=u, uni_label=label,
                               divisions=["All", "D1", "D2", "D3", "D4"])

    @app.route("/intel/architect")
    def intel_architect():
        division, gender, label, u = _universe(request)
        import app.scout_intel as si
        div_t = request.args.get("div", division)
        if div_t not in ("D1", "D2", "D3", "D4"):
            div_t = division
        pool = request.args.get("pool", "buried")
        if pool not in ("buried", "below", "any"):
            pool = "buried"
        def _num(name, cast, default):
            try:
                return cast(request.args.get(name, ""))
            except (TypeError, ValueError):
                return default
        min_ovr = max(0, min(80, _num("min_ovr", int, 0)))
        max_ovr = max(min_ovr, min(80, _num("max_ovr", int, 80)))
        min_str = max(0.0, min(99.0, _num("min_str", float, 0.0)))
        max_str = max(min_str, min(99.0, _num("max_str", float, 99.0)))
        n_squads = max(1, min(6, _num("squads", int, 3)))
        arch = si.lineup_architect(gender, target_division=div_t, pool=pool,
                                   min_ovr=min_ovr, max_ovr=max_ovr,
                                   min_str=min_str, max_str=max_str, n_squads=n_squads)
        return render_template("intel_architect.html", active="Analytics Bureau",
                               arch=arch, gender=gender, div_t=div_t, pool=pool,
                               min_ovr=min_ovr, max_ovr=max_ovr,
                               min_str=min_str, max_str=max_str, n_squads=n_squads,
                               u=u, uni_label=label, divisions=["D1", "D2", "D3", "D4"])

    @app.route("/intel/portal-search")
    def intel_portal_search():
        division, uni_gender, label, u = _universe(request)
        import app.scout_intel as si
        # Gender is a first-class filter here (not just the universe key): pick Men,
        # Women, or Both. Defaults to the current universe gender; one gender ~halves
        # the rows loaded. `all` merges both scans.
        gender = request.args.get("gender", uni_gender)
        if gender not in ("men", "women", "all"):
            gender = uni_gender
        div_f = request.args.get("div", "All")
        cls_f = request.args.get("class", "All")
        scope = request.args.get("scope", "all")
        state = request.args.get("state", "All")
        region = request.args.get("region", "All")
        sort = request.args.get("sort", "talent")
        q = request.args.get("q", "")
        rows = si.portal_search(gender, division=div_f, class_year=cls_f, scope=scope,
                                state=state, region=region, sort=sort, q=q)
        pg = paginate(rows, request.args.get("page", 1))
        return render_template("intel_portal_search.html", active="Analytics Bureau",
                               rows=pg.items, p=pg, total=len(rows), gender=gender,
                               div_f=div_f, cls_f=cls_f, scope=scope, state=state,
                               region=region, sort=sort, q=q, u=u, uni_label=label,
                               divisions=["All", "D1", "D2", "D3", "D4"],
                               classes=["All", "Fr", "So", "Jr", "Sr"],
                               genders=[("men", "Men"), ("women", "Women"), ("all", "Both")],
                               regions=["All"] + si.US_REGION_ORDER,
                               states=["All"] + si.portal_search_states(gender),
                               home_state=si.home_state, home_region=si.home_region)

    @app.route("/intel/scholarships")
    def intel_scholarships():
        division, gender, label, u = _universe(request)
        import app.scout_intel as si
        div_f = request.args.get("div", "All")
        rows = si.playing_time_watch(gender, division=div_f)
        pg = paginate(rows, request.args.get("page", 1))
        return render_template("intel_scholarships.html", active="Analytics Bureau",
                               rows=pg.items, p=pg, total=len(rows), gender=gender,
                               div_f=div_f, u=u, uni_label=label,
                               divisions=["All", "D1", "D2"])

    @app.route("/intel/lineups")
    def intel_lineups():
        division, gender, label, u = _universe(request)
        import app.scout_intel as si
        div_f = request.args.get("div", division)
        if div_f not in ("D1", "D2", "D3", "D4"):
            div_f = division
        confs = si.conference_list(div_f, gender)
        conf = request.args.get("conf") or (confs[0] if confs else "")
        highlight = request.args.get("team") or None
        lineups = si.conference_lineups(div_f, gender, conf, highlight=highlight)
        strength = si.conference_strength(div_f, gender)
        from app.ncaa import lineup_size
        return render_template("intel_lineups.html", active="Analytics Bureau",
                               gender=gender, u=u, uni_label=label, div_f=div_f, conf=conf,
                               confs=confs, lineups=lineups, strength=strength,
                               n_card=lineup_size(div_f),
                               highlight=highlight, divisions=["D1", "D2", "D3", "D4"],
                               scale_rows=_str_scale_rows())

    @app.route("/intel/fit/<pid>")
    def intel_fit(pid):
        division, gender, label, u = _universe(request)
        import app.scout_intel as si
        p, targets = si.fit_targets(gender, pid)
        if p is None:
            abort(404)
        return render_template("intel_fit.html", active="Analytics Bureau",
                               p=p, targets=targets, gender=gender, u=u, uni_label=label)

    @app.route("/intel/my-targets")
    def intel_my_targets():
        _division, _g, label, u = _universe(request)
        import app.scout_intel as si
        tg = si.targets_for_my_program(
            div_filter=request.args.get("div", "All"),
            sort=request.args.get("sort", "fit"),
            impact=request.args.get("impact", "top3"),
            upgrades_only=request.args.get("upgrades") == "1")
        pg = paginate(tg["targets"], request.args.get("page", 1)) if tg else None
        return render_template("intel_my_targets.html", active="Analytics Bureau",
                               tg=tg, p=pg, u=u, uni_label=label,
                               divisions=["All", "D1", "D2", "D3", "D4"])

    @app.route("/juniors/rankings")
    def junior_rankings():
        division, gender, label, u = _universe(request)
        rg = RECRUIT_GENDERS.get(gender, "male")
        grad_year = wd.recruiting_grad_year()   # the single active class — this year only
        scope = request.args.get("scope", "world")
        nation = request.args.get("nation", "")
        sort = request.args.get("sort", "rank")
        desc = request.args.get("dir", "desc") != "asc"
        boards = junior_nation_boards(rg, grad_year) if scope == "nation" and not nation else []
        rows = junior_ranking_rows(rg, grad_year, scope=scope, nation=nation, sort=sort, desc=desc)
        pg = paginate(rows, request.args.get("page", 1))
        from app.almanac import SORT_COLUMNS
        return render_template("junior_rankings.html", active="Recruiting", rows=pg.items,
                               p=pg, total=len(rows), gender=gender, grad_year=grad_year,
                               scope=scope, nation=nation, boards=boards, u=u, uni_label=label,
                               sort=sort, dir=("asc" if not desc else "desc"),
                               columns=SORT_COLUMNS, leaders=junior_leaders(rg, grad_year),
                               grad_years=[grad_year])

    @app.route("/juniors/feed.json")
    def junior_feed_json():
        _division, gender, _label, _u = _universe(request)
        rg = RECRUIT_GENDERS.get(gender, "male")
        grad_year = wd.recruiting_grad_year()   # the single active class — this year only
        return jsonify(junior_feed(rg, grad_year))

    @app.route("/juniors/tour")
    def junior_tour():
        division, gender, label, u = _universe(request)
        rg = RECRUIT_GENDERS.get(gender, "male")
        grad_year = wd.recruiting_grad_year()   # the single active class — this year only
        tier = request.args.get("tier", "")
        rows = junior_tournaments(rg, grad_year, tier=tier)
        pg = paginate(rows, request.args.get("page", 1))
        tiers = ["Grand Slam", "Masters", "Major", "Premier", "National", "Developmental", "State"]
        return render_template("junior_tournaments.html", active="Recruiting", rows=pg.items,
                               p=pg, total=len(rows), gender=gender, grad_year=grad_year,
                               tier=tier, tiers=tiers, u=u, uni_label=label,
                               grad_years=[grad_year])

    @app.route("/juniors/tournament")
    def junior_tournament():
        division, gender, label, u = _universe(request)
        rg = RECRUIT_GENDERS.get(gender, "male")
        grad_year = wd.recruiting_grad_year()   # the single active class — this year only
        t = junior_tournament_detail(rg, grad_year, request.args.get("t", ""))
        if t is None:
            abort(404)
        return render_template("junior_tournament.html", active="Recruiting", t=t,
                               gender=gender, grad_year=grad_year, u=u, uni_label=label)

    @app.route("/tools/junior-setup", methods=["GET", "POST"])
    def junior_setup():
        division, gender, label, u = _universe(request)
        if request.method == "POST":
            if request.form.get("reset"):
                reset_junior_setup()
            else:
                save_junior_setup(request.form)
            return redirect(url_for("junior_setup", u=u))
        return render_template("junior_setup.html", active="Tools",
                               view=junior_setup_view(), u=u, uni_label=label)

    @app.route("/editor")
    def editor():
        division, gender, label, u = _universe(request)
        # The pickers only need each school's name + conference — NOT the Power
        # Index, whose preseason path builds all ~366 rosters to rank them (~6s
        # cold). load_division is a cheap cached file read, so the editor opens
        # instantly and the conference filter is applied on that list directly.
        div = load_division(division, gender)
        conferences = conferences_for(division, gender)
        conf = request.args.get("conf", "All")
        if conf not in conferences:
            conf = "All"
        schools = sorted(p.school for p in div.programs
                         if conf == "All" or p.conf == conf)
        school = request.args.get("school")
        if school not in schools:
            school = schools[0] if schools else ""
        rows, head = editor_roster(division, gender, school)
        if rows is None:
            school = schools[0]
            rows, head = editor_roster(division, gender, school)
        from app import scholarships as sch
        schol = [{"division": d, "gender": g, **sch.limits(d, g)}
                 for d in ("D1", "D2", "D3", "D4") for g in ("men", "women")]
        prog = div.by_school(school)
        prestige = {"value": round((prog.prestige if prog else 0.5) * 100),
                    "overridden": school in ov.get_prestige()}
        academics = {"value": round((prog.academics if prog else 0.5) * 100),
                     "overridden": school in ov.get_academics()}
        conf_ratings = conference_ratings(division, gender, conf) if conf != "All" else None
        from app.ncaa import dual_format, lineup_size
        return render_template("editor.html", active="Editor", u=u, uni_label=label,
                               school=school, schools=schools, rows=rows, head=head,
                               n_lineup=lineup_size(division),
                               n_doubles=dual_format(division).n_doubles,
                               doubles_pin=ov.get_doubles().get(school) or [],
                               conferences=conferences, conf=conf, conf_ratings=conf_ratings,
                               groups=all_programs_grouped(gender), ov=active_overrides(),
                               scholarships=schol, prestige=prestige, academics=academics,
                               staff=coaching_staff(division, gender, school),
                               move_tree=coach_move_tree(),
                               all_schools=sorted(p.school for p in div.programs),
                               schol_elite=sch.limits("D3", "men", academics=0.95))

    def _pct01(field: str, default: float = 0.5) -> float:
        """Read a 0–100 form field as a 0..1 rating."""
        try:
            return float(request.form.get(field, str(default * 100))) / 100.0
        except (TypeError, ValueError):
            return default

    def _editor_redirect():
        # An edit made on the JHSAA's own page returns there, not to the college editor.
        if request.form.get("back") == "jhsaa":
            return redirect(url_for("jhsaa_programs", u=request.form.get("u", "D1-men"),
                                    g=request.form.get("g", "")))
        return redirect(url_for("editor", u=request.form.get("u", "D1-men"),
                                school=request.form.get("school", ""),
                                conf=request.form.get("conf", "All")))

    @app.route("/editor/prestige", methods=["POST"])
    def editor_prestige():
        school = request.form.get("school", "")
        if school:
            ov.set_prestige(school, _pct01("prestige"))
            reset_all()
        return _editor_redirect()

    @app.route("/editor/prestige/clear", methods=["POST"])
    def editor_prestige_clear():
        school = request.form.get("school", "")
        if school:
            ov.clear_prestige(school)
            reset_all()
        return _editor_redirect()

    @app.route("/editor/jhsaa-archetype", methods=["POST"])
    def editor_jhsaa_archetype():
        """Promote or demote a JHSAA program's archetype.

        Stored per SCHOOL NAME (a school's courts and coaching serve both its teams), so
        the owner can rewrite Jefferson's high-school pecking order as its history
        develops without touching generation code. `upstart` is deliberately absent: it
        is a temporary run the world rolls and expires by itself."""
        # ‼️ `jh_school`, not `school` — see the play-up route below. `school` on the
        # editor page is the COLLEGE program `_editor_redirect` returns to.
        from app import jhsaa as _jh
        school = request.form.get("jh_school") or request.form.get("school", "")
        kind = request.form.get("archetype", "")
        if school:
            # "none" DEMOTES a seeded program (a stored override that says "not one of
            # these"); anything else clears the override entirely, reverting the school to
            # whatever `data/jhsaa/archetypes.json` says it is. Two different intentions,
            # and a single "clear" could only express one of them.
            # ‼️ READ THE WHITELIST FROM `jhsaa.EDITABLE_ARCHETYPES`, never repeat it —
            # a literal tuple here is exactly the drift a new archetype (`neglect`) would
            # have to be added to twice, and the first version of this route was.
            if kind in _jh.EDITABLE_ARCHETYPES or kind == "none":
                ov.set_jhsaa_archetype(school, kind)
            else:
                ov.clear_jhsaa_archetype(school)
            reset_all()
        return _editor_redirect()

    @app.route("/editor/jhsaa-band", methods=["POST"])
    def editor_jhsaa_band():
        """Set one JHSAA program's talent tier (owner rule 2026-09) — a per-save
        override over the seed file, the archetype route's shape. A tier key sets
        it, "none" pins the ROLLED default over a seeded assignment, "clear" drops
        the override and reverts to the seed. Every choice binds from the NEXT
        cohort (`jhsaa.set_program_band`) — never the players already rostered."""
        from app import jhsaa as _jh
        # The card posts the program's IDENT (`jh_ident`); a typed display name
        # resolves through `ident_of_name` — six display names are also another
        # program's ident, so the two must not share one resolver.
        school = (request.form.get("jh_ident")
                  or _jh.ident_of_name(request.form.get("jh_school")
                                       or request.form.get("school", "")))
        tier = request.form.get("band", "")
        if school:
            if tier != "none" and _jh.band_tier(tier) is None:
                tier = "clear"
            # Keyed on the program's stable identity and recorded with a cutover.
            _jh.set_program_band(school, tier)
            reset_all()
            _jh.reset_schools()
        return _editor_redirect()

    @app.route("/editor/jhsaa-programs-bulk", methods=["POST"])
    def editor_jhsaa_programs_bulk():
        """The explorer's ACTION BAR: apply one change to every selected program.
        `field` is `band`, `archetype` or `playup`; `value` is a tier key, an
        archetype kind, a play-up choice (`up` / `hold`) or `clear` (back to the
        rolled default / untagged); `names` is one display name per line.

        Every branch writes the SEED FILE (owner decision 2026-09), the reason
        the retired paste-names forms did: the owner starts fresh databases and
        a per-save override cannot survive that. The per-school panel keeps the
        reversible per-save override for a one-off. Unknown names are skipped
        and reported, never invented; a program that cannot play up is reported,
        not written."""
        from app import jhsaa as _jh
        field = request.form.get("field", "")
        value = (request.form.get("value") or "").strip()
        names = (request.form.get("names") or "").splitlines()
        result = {"applied": [], "unknown": []}
        if field == "band" and value == "suggested":
            # Each selected program takes ITS OWN results-driven suggestion
            # (`jhsaa.suggested_bands`), one seed write per tier.
            sugg = _jh.suggested_bands()          # keyed on the roster identity
            by_tier: dict = {}
            for n in names:
                n = n.strip()
                tier = sugg.get(_jh.ident_of_name(n)) if n else None
                if tier:
                    by_tier.setdefault(tier, []).append(n)
                elif n:
                    result["unknown"].append(n)
            for tier, group_names in by_tier.items():
                got = _jh.bulk_edit_band_seed(tier, group_names, remove=False)
                result["applied"] += got["applied"]
                result["unknown"] += got["unknown"]
        elif field == "band":
            result = _jh.bulk_edit_band_seed(None if value == "clear" else value,
                                             names, remove=(value == "clear"))
        elif field == "archetype":
            if value == "clear":
                result = _jh.bulk_edit_archetype_seed(None, names, remove=True)
            elif value in _jh.EDITABLE_ARCHETYPES:
                result = _jh.bulk_edit_archetype_seed(value, names, remove=False)
            # The seed now says what the pass asked for; an older per-save
            # override on a touched school would silently outrank it on read.
            for n in result["applied"]:
                ov.clear_jhsaa_archetype(n)
        elif field == "playup":
            # Explicit: "up" plays the selection up, "hold" drops the seed flag.
            # Anything else — a stale client, a malformed post — is a NO-OP, never
            # read as the destructive "hold".
            if value == "up":
                result = _jh.bulk_edit_playup_seed("up", names)
            elif value == "hold":
                result = _jh.bulk_edit_playup_seed(None, names)
        reset_all()
        _jh.reset_schools()
        resp = redirect(url_for("jhsaa_programs", u=request.form.get("u", "D1-men"),
                                g=request.form.get("g", "")))
        msg = f"{len(result['applied'])} applied"
        if result.get("ineligible"):
            msg += f", {len(result['ineligible'])} too big to play up"
        if result.get("unknown"):
            msg += f", {len(result['unknown'])} unrecognized"
        # A cookie flash rather than a query string — a selection can be dozens
        # of names and the page restores its own state from the browser anyway.
        resp.set_cookie("jh_bulk_result", msg, max_age=30, samesite="Lax")
        return resp

    @app.route("/editor/jhsaa-band-tiers", methods=["POST"])
    def editor_jhsaa_band_tiers():
        """Rewrite the TIER TABLE itself — ranges, labels, wide flag, roll weight,
        and new rows — so retuning the ladder never needs a code change. Rows
        arrive as parallel `key[]`/`label[]`/`lo[]`/`hi[]`/`weight[]` lists plus
        `wide_<key>` checkboxes; a row with an empty key is dropped."""
        from app import jhsaa as _jh
        keys = request.form.getlist("key")
        labels = request.form.getlist("label")
        los = request.form.getlist("lo")
        his = request.form.getlist("hi")
        weights = request.form.getlist("weight")
        tiers = []
        for i, key in enumerate(keys):
            key = (key or "").strip().lower().replace(" ", "_")
            if not key:
                continue
            try:
                tiers.append({"key": key,
                              "label": labels[i] if i < len(labels) else key,
                              "lo": float(los[i]), "hi": float(his[i]),
                              "weight": float(weights[i] or 0) if i < len(weights) else 1,
                              "wide": bool(request.form.get(f"wide_{i}"))})
            except (ValueError, IndexError):
                continue
        if tiers:
            _jh.set_band_tiers(tiers)
            reset_all()
            _jh.reset_schools()
        return redirect(url_for("jhsaa_program_tiers", u=request.form.get("u", "D1-men")))

    @app.route("/editor/jhsaa-playup", methods=["POST"])
    def editor_jhsaa_playup():
        """Rule on whether — and to WHICH classification — a JHSAA program plays up.

        Stored per SCHOOL NAME like the archetype above, and layered the same way over
        the `play_up` seed list in `data/jhsaa/schools.json`. `play_up` is either:
        "yes" (the seed-list one-step-up default, kept for backward compatibility),
        a real group string ("7A") naming exactly where the program should compete —
        owner rule 2027-09, since real associations approve play-up applications
        annually and for a program can move more than one class — "no" (hold a
        seeded program in its own class), or empty (clear the override so the file
        decides again). Four different intentions, never conflated into one field.

        ‼️ This moves which CHAMPIONSHIP a program enters, not how good it is — the
        league, the ladder, State and All-State all follow `group` while `_TALENT`
        keeps reading the school's own class. That is a wider blast radius than an
        archetype, so the school cache falls too."""
        # ‼️ `jh_school`, not `school`. The editor page's own `school` field is the
        # COLLEGE program in context and `_editor_redirect` reads it to come back to
        # the right page — posting a JHSAA name in it would send the editor to a school
        # its division has never heard of. Falls back to `school` so an existing caller
        # keeps working.
        school = request.form.get("jh_school") or request.form.get("school", "")
        choice = (request.form.get("play_up", "") or "").strip()
        if school:
            from app import jhsaa as _jh
            row = next((r for r in _jh.playup_rows() if r["name"] == school), None)
            if choice == "no":
                ov.set_jhsaa_playup(school, "no")
            elif choice == "yes":
                # The seed-list one-step default, stored as an explicit target so
                # it re-validates the same way any other stored group does.
                if row and _jh.can_play_up(row["classification"]):
                    ov.set_jhsaa_playup(school, _jh.play_up_group(row["classification"]))
            elif choice in _jh.GROUPS:
                # ‼️ SERVER-SIDE ELIGIBILITY, same principle as before, generalized:
                # a hand-rolled POST is not the picker, so the target is re-checked
                # against `valid_playup_target` (eligible AND strictly above the
                # program's own class) rather than trusted from the form.
                if row and _jh.valid_playup_target(row["classification"], choice):
                    ov.set_jhsaa_playup(school, choice)
            else:
                ov.clear_jhsaa_playup(school)
            _jh.reset_schools()
            reset_all()
        return _editor_redirect()

    @app.route("/editor/jhsaa-read", methods=["POST"])
    def editor_jhsaa_read():
        """THE OWNER'S COACH READ (owner spec 2026-09): an offset, in OVR points, on
        how THIS program's coach evaluates one player — the way the owner says "I
        want this coach to value this kid more and keep them". It modifies the
        judgment (`coach_eval`'s read) and never pins a position; the projected
        ladder, and so the rising-freshman portal, read the result."""
        from app import overrides as ov
        gender = request.form.get("gender", "")
        school = request.form.get("jh_school", "")
        pid = request.form.get("jh_pid", "")
        if pid and school:
            if request.form.get("do") == "clear":
                ov.clear_jhsaa_read(pid)
                result = "Coach's read cleared."
            else:
                try:
                    delta = float(request.form.get("jh_read", ""))
                except ValueError:
                    delta = None
                if delta is None:
                    result = "Enter a number of OVR points (e.g. 4 or -3)."
                else:
                    delta = max(-15.0, min(15.0, delta))
                    ov.set_jhsaa_read(pid, school, delta)
                    result = f"{school}'s coach now reads this player {delta:+.1f}."
            reset_all()              # the ladder (and the season memo) moved
        else:
            result = "Missing information — read not saved."
        resp = redirect(url_for("jhsaa_player", school=school, pid=pid,
                                u=request.form.get("u", "D1-men"), g=gender))
        resp.set_cookie("jh_transfer_result", result, max_age=30, samesite="Lax")
        return resp

    @app.route("/editor/jhsaa-transfer", methods=["POST"])
    def editor_jhsaa_transfer():
        """Move a JHSAA player to another program, effective an offseason. No
        eligibility, no sit-out, no search — the owner has already decided who
        moves; this just makes it stick every year from `jh_year` on.

        Lives off the player's own card, which already has everything the record
        needs EXCEPT the seat number (never stored — `resolve_seat` recovers it by
        brute force over the pid, which is a one-way hash of it)."""
        from app import jhsaa as _jh
        gender = request.form.get("gender", "")
        from_school = request.form.get("jh_from_school", "")
        pid = request.form.get("jh_pid", "")
        to_school = request.form.get("jh_to_school", "").strip()
        try:
            # Forms speak DISPLAYED years; entry year is a pid component and the
            # move year keys the ledger, so both convert to identity here, once.
            entry = int(request.form.get("jh_entry", "")) + wd.display_offset()
            year = int(request.form.get("jh_year", "")) + wd.display_offset()
        except ValueError:
            entry = year = None
        # A flash cookie, same pattern as the archetype bulk editor's
        # `jh_bulk_result`: the form used to fail SILENTLY on a misspelled or
        # unrecognized destination — a redirect back to an unchanged page with
        # nothing to say why. Every branch below now leaves a one-line result.
        result = None
        # ‼️ THE ORIGIN COMES OFF THE RECORD, NEVER OFF THE PAGE. A pid is a one-way
        # hash of (ORIGIN identity, gender, entry year, seat), so it is the only
        # school this player can be regenerated from — and once they have moved, the
        # page you are looking at is their NEW school. Resolving the seat against
        # that fails, which is exactly why a second move used to be impossible.
        existing = _jh.transfer_for(pid) if pid else None
        origin_name = (existing or {}).get("from") or from_school
        undo_year = request.form.get("jh_undo_year", type=int)
        if undo_year is not None:
            undo_year += wd.display_offset()
        if pid and request.form.get("do") == "undo":
            # One hop, or the lot. Undoing a MOVE leaves the rest of the career
            # standing — the whole point of keeping a history.
            ov.clear_jhsaa_transfer(pid, undo_year)
            reset_all()
            result = ("Move undone." if undo_year is not None
                      else "Transfer history cleared.")
        elif from_school and pid and entry is not None and year is not None:
            origin = next((s for s in _jh.load_schools(gender) if s.name == origin_name), None)
            # Where they play in the season this move takes effect — which is what a
            # destination has to differ from, and is NOT the origin once they have
            # already moved once.
            now_at = _jh.transfer_school(existing, year) if existing else from_school
            if origin is None:
                result = f"Could not find {origin_name} — try again."
            elif not to_school:
                ov.clear_jhsaa_transfer(pid)
                reset_all()
                result = "Transfer cancelled."
            elif to_school == now_at:
                result = f"{to_school} is already their school in {year}."
            elif not any(s.name == to_school for s in _jh.load_schools(gender)):
                result = f'No {gender} program named "{to_school}" — pick one from the list.'
            else:
                seat = _jh.resolve_seat(origin, entry, pid)
                if seat is None:
                    result = "Could not resolve this player's roster seat — transfer not saved."
                else:
                    ov.set_jhsaa_transfer(pid, origin_name, gender, entry, seat,
                                          to_school, year)
                    reset_all()
                    back = " back" if to_school == origin_name else ""
                    result = f"Moving{back} to {to_school}, effective the {year} offseason."
        else:
            result = "Missing information — transfer not saved."
        # A move made inline from the transfers page's candidates board returns
        # THERE (with its search re-run), not to a player card nobody was on.
        if request.form.get("back") == "transfers":
            resp = redirect(url_for("jhsaa_transfers", u=request.form.get("u", "D1-men"),
                                    g=gender, find=1, mm=request.form.get("mm", 5),
                                    gr=request.form.get("gr", "both")))
        else:
            resp = redirect(url_for("jhsaa_player", school=from_school, pid=pid,
                                    u=request.form.get("u", "D1-men"), g=gender))
        resp.set_cookie("jh_transfer_result", result, max_age=30, samesite="Lax")
        return resp

    @app.route("/editor/academics", methods=["POST"])
    def editor_academics():
        school = request.form.get("school", "")
        if school:
            ov.set_academics(school, _pct01("academics"))
            reset_all()
        return _editor_redirect()

    @app.route("/editor/academics/clear", methods=["POST"])
    def editor_academics_clear():
        school = request.form.get("school", "")
        if school:
            ov.clear_academics(school)
            reset_all()
        return _editor_redirect()

    @app.route("/editor/conf_prestige", methods=["POST"])
    def editor_conf_prestige():
        conf = request.form.get("conf", "")
        if conf and conf != "All":
            ov.set_conf_prestige(conf, _pct01("conf_prestige"))
            reset_all()
        return _editor_redirect()

    @app.route("/editor/conf_prestige/clear", methods=["POST"])
    def editor_conf_prestige_clear():
        conf = request.form.get("conf", "")
        if conf:
            ov.clear_conf_prestige(conf)
            reset_all()
        return _editor_redirect()

    @app.route("/editor/conf_academics", methods=["POST"])
    def editor_conf_academics():
        conf = request.form.get("conf", "")
        if conf and conf != "All":
            ov.set_conf_academics(conf, _pct01("conf_academics"))
            reset_all()
        return _editor_redirect()

    @app.route("/editor/conf_academics/clear", methods=["POST"])
    def editor_conf_academics_clear():
        conf = request.form.get("conf", "")
        if conf:
            ov.clear_conf_academics(conf)
            reset_all()
        return _editor_redirect()

    @app.route("/editor/scholarship", methods=["POST"])
    def editor_scholarship():
        from app import scholarships as sch
        u = request.form.get("u", "D1-men")
        for d in ("D1", "D2", "D3", "D4"):
            for g in ("men", "women"):
                kwargs = {}
                count_raw = request.form.get(f"count_{d}_{g}")
                cap_raw = request.form.get(f"cap_{d}_{g}")
                rate_raw = request.form.get(f"rate_{d}_{g}")
                if count_raw not in (None, ""):
                    try:
                        kwargs["count"] = int(count_raw)
                    except ValueError:
                        pass
                if cap_raw not in (None, ""):
                    try:
                        kwargs["cap"] = float(cap_raw)
                    except ValueError:
                        pass
                if rate_raw not in (None, ""):
                    try:
                        kwargs["rate"] = float(rate_raw)
                    except ValueError:
                        pass
                if kwargs:
                    sch.set_limit(d, g, **kwargs)
        elite = {}
        for field, key, cast in (("count_elite", "count", int),
                                 ("cap_elite", "cap", float), ("rate_elite", "rate", float)):
            raw = request.form.get(field)
            if raw not in (None, ""):
                try:
                    elite[key] = cast(raw)
                except ValueError:
                    pass
        if elite:
            sch.set_elite_limit(**elite)
        reset_all()
        return redirect(url_for("editor", u=u))

    @app.route("/editor/scholarship/reset", methods=["POST"])
    def editor_scholarship_reset():
        from app import scholarships as sch
        sch.clear_overrides()
        reset_all()
        return redirect(url_for("editor", u=request.form.get("u", "D1-men")))

    def _apply_editor_moves(moves: list[tuple[str, str]]):
        """Commit editor moves — ALL of them under a single invalidation, because
        `reset_all()` + the move-version prime stamp make the next full-world page
        rebuild every roster; paying that once per player was the old per-row flow's
        friction. During the fall-portal hold the moves become portal ADDs instead
        (two-stint history + balancing cascade; they land at portal commit)."""
        w = wd.load_world()
        if w and sm.FALL_PORTAL_ENABLED and wd._all_in_fall_portal(DEFAULT_SEED, w):
            if not ov.get_proposals(w["year"]):
                wd.run_fall_portal()
            for pid, dest in moves:
                wd.add_fall_portal_mover(DEFAULT_SEED, pid, dest)
            return redirect(url_for("fall_portal"))
        for pid, dest in moves:
            ov.set_move(pid, dest)
        reset_all()                                    # ONCE for the whole batch
        return None

    @app.route("/editor/move", methods=["POST"])
    def editor_move():
        u = request.form.get("u", "D1-men")
        school = request.form.get("school", "")
        pid = request.form.get("pid", "")
        dest = request.form.get("dest", "")
        if pid and dest:
            resp = _apply_editor_moves([(pid, dest)])
            if resp:
                return resp
        return redirect(url_for("editor", u=u, school=school))

    @app.route("/editor/move_batch", methods=["POST"])
    def editor_move_batch():
        # One POST for the whole roster: every `dest_<pid>` field whose destination
        # differs from the current school becomes a move; unchanged rows are ignored.
        _division, gender, _label, u = _universe(request)
        school = request.form.get("school", "")
        moves = [(k[5:], v) for k, v in request.form.items()
                 if k.startswith("dest_") and v and v != school]
        # Guard: a player may only move to a program of their OWN gender. The MOVE
        # picker is already gender-filtered, but a hand-crafted POST could still name
        # a men's program for a women's player (or vice versa) — drop those silently.
        same_gender = {s for _lbl, slist in all_programs_grouped(gender) for s in slist}
        moves = [(pid, dest) for pid, dest in moves if dest in same_gender]
        if moves:
            resp = _apply_editor_moves(moves)
            if resp:
                return resp
        if (request.form.get("next") or "").startswith("/desk"):
            return redirect(request.form["next"])
        return redirect(url_for("editor", u=u, school=school))

    @app.route("/editor/lineup", methods=["POST"])
    def editor_lineup():
        division, gender, label, u = _universe(request)
        school = request.form.get("school", "")
        pid = request.form.get("pid", "")
        direction = request.form.get("dir", "")
        rows, _ = editor_roster(division, gender, school)
        order = [r["pid"] for r in (rows or [])]
        if pid in order:
            i = order.index(pid)
            j = i - 1 if direction == "up" else i + 1
            if 0 <= j < len(order):
                order[i], order[j] = order[j], order[i]
                ov.set_lineup(school, order)
                reset_lineup()
        return redirect(url_for("editor", u=u, school=school))

    @app.route("/editor/clear_move", methods=["POST"])
    def editor_clear_move():
        u = request.form.get("u", "D1-men")
        school = request.form.get("school", "")
        pid = request.form.get("pid", "")
        if pid:
            ov.clear_move(pid)
            reset_all()
        return redirect(url_for("editor", u=u, school=school))

    @app.route("/editor/clear_lineup", methods=["POST"])
    def editor_clear_lineup():
        u = request.form.get("u", "D1-men")
        school = request.form.get("school", "")
        if school:
            ov.clear_lineup(school)
            reset_lineup()
        return redirect(url_for("editor", u=u, school=school))

    @app.route("/editor/doubles", methods=["POST"])
    def editor_doubles():
        # Pin an INDEPENDENT doubles lineup: the division's doubles-line count
        # (D1 fields 5 pairs, the rest 3) as d{i}a/d{i}b pids. Players may be ANY
        # roster member, not just singles starters (doubles specialists).
        # Rejected unless all pids are distinct roster members.
        from app.ncaa import dual_format
        division, gender, label, u = _universe(request)
        school = request.form.get("school", "")
        n_d = dual_format(division).n_doubles
        slots = [x for i in range(1, n_d + 1) for x in (f"d{i}a", f"d{i}b")]
        pids = [request.form.get(s, "").strip() for s in slots]
        rows, _ = editor_roster(division, gender, school)
        valid = {r["pid"] for r in (rows or [])}
        if all(p in valid for p in pids) and len(set(pids)) == 2 * n_d:
            ov.set_doubles(school, pids)
            reset_lineup()
        return redirect(url_for("editor", u=u, school=school))

    @app.route("/editor/clear_doubles", methods=["POST"])
    def editor_clear_doubles():
        u = request.form.get("u", "D1-men")
        school = request.form.get("school", "")
        if school:
            ov.clear_doubles(school)
            reset_lineup()
        return redirect(url_for("editor", u=u, school=school))

    @app.route("/editor/reset", methods=["POST"])
    def editor_reset():
        u = request.form.get("u", "D1-men")
        school = request.form.get("school", "")
        ov.clear_all()
        reset_all()
        return redirect(url_for("editor", u=u, school=school))

    @app.route("/season")
    def season_hub():
        division, gender, label, u = _universe(request)
        sid = sm.get_or_create(division, gender, seed=wd.current_year_seed())
        s = sm.load_season(sid)
        cw, tw = s["current_week"], s["total_weeks"]
        all_week = sm.week_duals(sid, cw) if s["phase"] == "regular" and cw <= tw else []
        # The week is ~500+ duals, so search it BY CONFERENCE: pick a league and see
        # every game its teams play that week (conference AND non-conference). Order
        # by the two teams' combined Power Index so the marquee matchups lead.
        conf_of = {p.school: p.conf_abbr for p in sm.load_division(division, gender).programs}
        week_confs = sorted({conf_of.get(d["home"]) for d in all_week}
                            | {conf_of.get(d["away"]) for d in all_week} - {None})
        conf_sel = request.args.get("conf", "All")
        pi = sm.power_index(sid)
        rank = {s: i + 1 for i, s in enumerate(sorted(pi, key=lambda s: pi[s].pi, reverse=True))} if pi else {}
        if pi:
            all_week.sort(key=lambda d: (pi[d["home"]].pi if d["home"] in pi else 0)
                          + (pi[d["away"]].pi if d["away"] in pi else 0), reverse=True)
        for d in all_week:
            d["home_rank"], d["away_rank"] = rank.get(d["home"]), rank.get(d["away"])
            d["home_conf"], d["away_conf"] = conf_of.get(d["home"]), conf_of.get(d["away"])
        if conf_sel != "All":
            upcoming = [d for d in all_week
                        if conf_sel in (conf_of.get(d["home"]), conf_of.get(d["away"]))]
        else:
            upcoming = all_week[:16]
        last = sm.recent_duals(sid)
        champions = {}
        if s["phase"] in ("ncaa", "complete") and s["champion"]:
            try:
                champions = __import__("json").loads(s["champion"]) if s["phase"] == "ncaa" else {}
            except Exception:
                champions = {}
        # One national_top call for the whole field: the top 15 is the table, and
        # the coached team's own row is appended when it sits below the cut.
        from app import worldconfig
        from .state import current_world_stage
        prog = worldconfig.user_program()
        my_school = (prog["school"] if prog and prog["division"] == division
                     and prog["gender"] == gender else None)
        field = sm.national_top(sid, 10 ** 6)
        top = field[:15]
        me_row = next((r for r in field[15:] if r["school"] == my_school), None)
        return render_template("season.html", active="Season", s=s, u=u, uni_label=label,
                               upcoming=upcoming, n_week=len(all_week), week_confs=week_confs,
                               conf_sel=conf_sel, last=last, top=top, me_row=me_row,
                               my_school=my_school, n_rated=len(field), crest=crest,
                               season_year=wd.display_base_year() + (wd.load_world()["year"] if wd.exists() else 0),
                               tabs=current_world_stage()["tabs"],
                               bubble=sm.bubble_watch(sid), ita_champ=sm.indoor_champion(sid))

    # NOTE: there is deliberately NO /season/advance. The Season Hub used to carry
    # its own advance button, which stepped only the universe the page was showing
    # and left the world clock (and every other universe) behind — see
    # docs/AAR-universe-desync-season-hub-advance.md. `world_advance` is the single
    # advance route; the hub's header button is the single advance control.

    @app.route("/season/standings")
    def season_standings():
        division, gender, label, u = _universe(request)
        sid = sm.get_or_create(division, gender, seed=wd.current_year_seed())
        standings = sm.standings(sid)
        conferences = sorted(standings)
        conf = request.args.get("conf")
        if conf not in standings:
            conf = conferences[0] if conferences else ""
        from .state import attach_power6, ranking_rows
        table = attach_power6(division, gender, standings.get(conf, []))
        # The national rank rides with each team (a standing travels with its
        # context), and before a single conference dual the table is ordered by
        # roster strength instead of the alphabet a 0-0 tie falls back to.
        nat = {r.school: r.rk for r in ranking_rows(division, gender)}
        for r in table:
            r["natl"] = nat.get(r["school"])
        preconf = not any(r["cw"] + r["cl"] for r in table)
        if preconf:
            table = sorted(table, key=lambda r: r.get("p6_rank") or 999)
        return render_template("season_standings.html", active="Season", u=u, uni_label=label,
                               conferences=conferences, conf=conf, crest=crest, table=table,
                               preconf=preconf)

    @app.route("/season/schedule")
    def season_schedule():
        division, gender, label, u = _universe(request)
        sid = sm.get_or_create(division, gender, seed=wd.current_year_seed())
        groups = dict(conference_schools(division, gender))
        conferences = sorted(groups)
        conf = request.args.get("conf")
        school = request.args.get("school")
        if conf in groups:
            schools = groups[conf]
            if school not in schools:
                school = schools[0]
        else:
            school = school or ("Oregon" if "Oregon" in [s for g in groups.values() for s in g]
                                else conferences and groups[conferences[0]][0])
            conf = team_conference(division, gender, school) or (conferences[0] if conferences else "")
            schools = groups.get(conf, [school])
        rows = sm.team_schedule(sid, school)
        import datetime
        base = datetime.date(2026, 1, 16)
        for r in rows:
            day = base + datetime.timedelta(weeks=int(r["week"]) - 1)
            r["date"] = f"{day:%a, %b} {day.day}"
        return render_template("season_schedule.html", active="Season", u=u, uni_label=label,
                               rows=rows, school=school, schools=schools,
                               conferences=conferences, conf=conf, crest=crest,
                               abbr=crest(school)[0], color=crest(school)[1])

    @app.route("/season/dual/<int:dual_id>")
    def season_dual(dual_id):
        division, gender, label, u = _universe(request)
        d = sm.dual_detail(dual_id)
        if not d:
            abort(404)
        # Panel captions from the dual AS RECORDED (line counts), so historical
        # 6+3 box scores in a converted save stay labeled correctly; the scoring
        # rule comes from the division's format when the shape matches it, else
        # the classic consolidated rule the old duals were played under.
        from app.ncaa import dual_format
        from engine import CLASSIC
        n_s = sum(1 for ln in d["lines"] if (ln.get("slot") or "").startswith("S"))
        n_d = sum(1 for ln in d["lines"] if (ln.get("slot") or "").startswith("D"))
        f = dual_format(division)
        fmt = f if (n_s, n_d) == (f.n_singles, f.n_doubles) else CLASSIC
        dbl_label = (f"win {fmt.n_doubles // 2 + 1} of {fmt.n_doubles} → 1 team point"
                     if fmt.doubles_team_point else f"{n_d} pairs · 1 team point each")
        sgl_label = f"{n_s} courts · 1 team point each · clinch at {fmt.clinch}"
        # Match Center — Statistics tab (grouped box-stat comparison, read-only
        # off data already persisted on this dual) and Matches tab (past
        # meetings between these two same schools). See app/matchcenter.py.
        import app.matchcenter as mc
        stat_groups = mc.stat_groups(mc.sum_college_lines(d["lines"]))
        meetings = sm.prior_meetings(d["home"], d["away"], dual_id, d["gender"])
        for m in meetings:
            m["url"] = url_for("season_dual", dual_id=m["id"], u=u)
        series = mc.summarize_series(meetings, d["home"], d["away"])
        return render_template("season_dual.html", active="Season", u=u, uni_label=label,
                               d=d, crest=crest, dbl_label=dbl_label, sgl_label=sgl_label,
                               stat_groups=stat_groups, meetings=meetings, series=series)

    return app


def main():
    port = int(os.environ.get("PORT", "5000"))
    # ‼️ THE DEBUG RELOADER RUNS TWO PROCESSES, and both used to run the boot
    # warm. The parent only watches files and never serves a page, so it now
    # skips the warm; the child (WERKZEUG_RUN_MAIN) is the server. The JHSAA lab
    # runs no reloader at all: its save is a long-lived universe, nobody edits
    # code under it, and a reload restarts the warm mid-session.
    lab = bool(os.environ.get("JHSAA_LAB_MODE"))
    reloader = not lab
    serving = (not reloader) or os.environ.get("WERKZEUG_RUN_MAIN") == "true"
    create_app(boot_warm=serving).run(host="0.0.0.0", port=port, debug=True,
                                      use_reloader=reloader)


if __name__ == "__main__":
    main()
