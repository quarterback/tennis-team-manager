# Where things are, and how you get around

This is the map of the college game's screens. Screen design starts from
here. Written January 1, 2027, after Ron reported that the desktop game has
no menu structure that works: parts of it cannot be reached, and the season
gets stuck on the transfer portal.

The game ships only as a desktop program. Its window has no address bar and
no browser buttons, so the bar at the top of the page is the whole way
around. The model is the one Ron approved for Viperball the day before
(`viperball/docs/ui-decisions.md`): Tony La Russa Baseball's one bar of a
few named menus, with Out of the Park's always-present play button. His
Scrumptious UI guide (`scrumptious-ui` on npm) supplied the navigation rules
and the layout checker.

## Who plays, and what they come for

One person, with one save. They either coach a team or watch a league they
run by hand. Most visits are one of these.

1. Play the next step and see what happened.
2. Finish a review the season has stopped on (the fall portal, awards).
3. Look at one team, then one player, then come back.
4. Check a table (standings, rankings, a bracket) and go on to another.
5. Work the recruiting board and the portals.
6. Step outside the season (juniors, the pro tour, the editor) and return.

## What was counted first

A script opened every page it could reach by clicking from the menus on a
fresh career save at the desktop window's size, 1220 by 752: 190 pages, 110
kinds of page. Nothing was changed until these were known.

| What was counted | Before | Now |
| --- | --- | --- |
| Pages with a Back button | 0 of 185 | 188 of 190 (the title screen and credits have their own) |
| Fall portal: distance from the top of the page to the menu bar | 1,850 px | 0 |
| Fall portal: distance to the Commit button | about 2,060 px | in the bar, at the top |
| Height of the bar | 106 px, two rows | 54 px, one row |
| Entries in the menus | 59 | 69 |
| Screens with no way in at this window size | 7 | 0 |
| Pages that end in a bare "Not Found" with no bar | any bad link, and 3 menu entries | 0 |
| Menus that open only on hover | 8 of 8 | 0 |
| A menu taller than a short window | cut off (World was 541 px) | scrolls inside itself |

The seven screens with no way in: Search (a field the bar dropped under
1,240 px), Polls, the preseason portal, the fall portal outside its week,
Job offers and Plan schedule (each linked from the Clubhouse in one state
only) and the Season report. The three menu entries that dead-ended were the
pro tour's Schedule, Leaders and Draft before a pro league exists.

## What made the season stick

The fall portal page was broken, not hidden. Its pro free agent table had
been pasted inside the page's title. The shell prints the title three times
in the head of the page, so the table was drawn twice above the menu bar.
The bar, the slate and the Commit button sat 1,850 px down, below the fold
of a page that opens on a list with no way out of it. The bar's own button read
"Review fall portal" and linked to the page it was already on.

Both are fixed. The table follows the slate, where the December revision
meant it to go. On the portal page the bar's button is "Commit portal", and
committing opens the season overview.

One more fault sat behind it. The page kept its Add, Sign and Commit
controls after the week had passed, and a late commit would have stamped a
second set of fall moves onto a season already under way. Outside its week
the page is now a record to read, and the commit is refused.

## The menu bar

One row, on every page, in this order.

1. **Back** and **Forward**. Alt+Left and Alt+Right work too, and Command+[
   and Command+] on a Mac. Back returns to the page you came from.
2. **The court mark.** Opens the title screen.
3. **The menus.** Each drops down on a click. One is open at a time. Once
   one is open, moving along the bar opens the next. The arrow keys move
   through them and Escape closes.
4. **The division picker.** Which division and gender the pages show.
5. **The date and stage.** A link to the season overview.
6. **The play button.** It names the next step: Run NIT Kickoff, Advance
   week, Run conference tournaments, Run awards. After it runs you stay on
   the page you were on.

| Menu | What is in it |
| --- | --- |
| Game | Title screen, New game, Save a copy, Divisions and settings, Guide, Methodology, Credits, Color scheme |
| My team (when you coach one) | Clubhouse, Roster, Schedule, Plan schedule, Preseason, Transfer targets, Season report, Job offers |
| Season | Overview, Dashboard, Results, Schedule, Standings, Rankings, Polls, All teams, Injuries, Preseason NIT, NCAA bracket, Bracket projection, Singles championship, Doubles championship, World Cups, Awards, Hall of Fame |
| Recruiting | Desk, Recruiting hub, Recruiting board, Signing tracker, Scholarship economy, The Wire, Transfer portal, Portal rankings, Portal search, Fall portal, Preseason portal, Staff search |
| Juniors | High school, High school transfers, Junior rankings, Junior tour, Junior tour setup |
| Analytics | Overview, Team scanner, Lineup Architect, Lineup Lab, Underplaced talent, Playing time, Data portal |
| Pro tour | Overview, Schedule, Leaders, Draft, Alumni, Hall of Fame |
| Tools | Search, Editor, Dual match, Custom bracket, Clinch Report, Rebuild report, Export research data |

Rules.

- The menus are the same on every page. The menu and the entry for the page
  you are on are marked.
- Before a save exists the bar has the Game menu alone and no play button.
- The high school game has two menus, High school and Tools, and a Manage
  seasons button. Its season pages keep the association's own section rail
  under the bar.
- The bar uses words. No arrows and no three-line menu sign.
- Every screen that has no parent record is in a menu. A team, a player, a
  coach, a recruit and a box score are reached from the lists that name them.
- Width is given up in this order: the stage name under 1,290 px, the date
  under 1,100, then the menus fold behind one Menu button under 1,000. Back
  and the play button never give way. The desktop window opens at 1,220 and
  can shrink to 800 by 540.

What moved, and why.

| Was | Now | Why |
| --- | --- | --- |
| "Your team", "World", "Management", "Simulate" | My team, Season, Recruiting, and the events filed under Season | Named for what is in them. The championships and the cups are season events, not a separate mode. |
| Search field in the bar | Tools, Search | The field was dropped at the desktop window's width. Command+K still opens the quick search. |
| Color scheme and "Start a new league" behind an unlabelled icon | Game menu | Both are rare, and both are about the game, not the season. |
| "All divisions" in World | Game, Divisions and settings | The page is the all-division summary and the save's settings. |
| Data portal in World | Analytics | It is a numbers page. |
| My transfer targets and Portal search in Analytics Bureau | My team and Recruiting | They are about your team and the portal. |
| Dual match and Custom bracket in Simulate | Tools | They run outside the season and change nothing in it. |
| "Class signed" in the bar | Removed from the bar | It was already hidden under 1,380 px. The Signing tracker holds it. |
| The drawer and its three-line button | Removed | The Menu button (a word) folds the same menus in a narrow window. |

## Screens and the question each one answers

| Screen | You come here to | Kind | Shows first | Further detail |
| --- | --- | --- | --- | --- |
| Title screen | Continue, start over or save a copy | Transaction | Continue | Guide, credits |
| New game | Set up a league and pick a team | Transaction | Seed, mix, divisions | Region weights |
| Divisions and settings | See every division at once, change the save's settings | Dashboard | Top five per division | Settings behind a disclosure |
| Season overview | See where the season stands | Dashboard | Power Index, latest results | Season tabs for each event |
| Dashboard | See what happened this week | Dashboard | Ranking moves, ranked duals | Cut line and seeds |
| Results, Schedule | Find a dual by week | Explorer | One week | The box score |
| Standings | Follow a conference race | Explorer | One conference | Other conferences by a switch |
| Rankings, Polls | Compare every team on one measure | Explorer | The ranked table | A team |
| All teams | Find a team | Explorer | The index | A team |
| A team, a player, a coach | Know one program or person | Explorer | Identity and this season | Career, relationships |
| Preseason NIT, NCAA bracket, Singles, Doubles, World Cups | Follow a title | Dashboard | The draw | Each dual |
| Bracket projection | See who is in if the season ended today | Explorer | The projected field | Bubble |
| Awards, Hall of Fame | Read the honors | Publication | This season's list | Past years |
| Injuries | See who is hurt | Explorer | The list | A player |
| Clubhouse | Run the team you coach | Instrument | Lineup and next dual | Report, offers |
| Preseason, Plan schedule | Set up the coming season | Transaction | What is left to do | |
| Desk | Work through the week's decisions | Dashboard | What needs you | Panels |
| Recruiting hub, board, a recruit | Pick and follow recruits | Explorer | The class | A recruit |
| Signing tracker, The Wire | See who signed where | Explorer | Newest first | A team's class |
| Scholarship economy | See what each program can spend | Explorer | Budgets | |
| Transfer portal, Portal rankings, Portal search | Find a transfer | Explorer | The pool | A fit report |
| Fall portal, Preseason portal | Approve the moves the season stopped for | Transaction | The slate | Pro free agents |
| Staff search | Find a coach | Explorer | The pool | A coach |
| High school | Follow Jefferson's season | Dashboard | The front page | Its own section rail |
| Junior rankings, Junior tour | Follow juniors before they sign | Explorer | The ranking | A tournament |
| Analytics pages | Test a lineup or find misplaced talent | Instrument | The tool | |
| Pro tour pages | Follow the graduates' league | Dashboard | Standings | A franchise, a player |
| Search | Find a person by name | Explorer | The field | |
| Editor | Change the world by hand | Instrument | The program | |
| Dual match, Custom bracket | Play something outside the season | Instrument | The setup | |
| Clinch Report, Rebuild report, Export | Read or produce the season's report | Publication | The report | |
| Guide, Methodology, Credits | Read how it works | Publication | Contents | |

## Every page address and where it lives

Fragments that load inside another page (hover cards, desk panels, the quick
search list, medal art, the JSON feeds) and the two health checks have no
place in a menu and are left out.

| Address | Home |
| --- | --- |
| `/title`, `/credits`, `/start`, `/export/db`, `/world`, `/guide`, `/methodology` | Game |
| `/my-program`, `/my-program/schedule`, `/my-program/report`, `/my-program/offers`, `/preseason`, `/intel/my-targets` | My team |
| `/teams?school=` and `/season/schedule?school=` for the coached team | My team (Roster, Schedule) |
| `/season`, `/`, `/results`, `/season/schedule`, `/season/standings`, `/rankings`, `/polls`, `/teams`, `/injuries` | Season |
| `/season/ita`, `/ncaa`, `/projection`, `/singles-championship`, `/doubles-championship`, `/world-cups`, `/awards`, `/hall-of-fame` | Season |
| `/awards/archive` | From Awards |
| `/player/<id>`, `/coach/<id>`, `/season/dual/<id>` | From a team, a ranking, a result or a bracket |
| `/desk`, `/recruiting/hub`, `/recruiting`, `/recruiting/signings`, `/recruiting/economy`, `/wire` | Recruiting |
| `/transfers`, `/portal-rankings`, `/intel/portal-search`, `/fall-portal`, `/preseason-portal`, `/staff-search` | Recruiting |
| `/recruit/<id>`, `/recruiting/team/<school>`, `/intel/fit/<id>` | From the recruiting board, the Clubhouse or Portal search |
| `/jhsaa`, `/jhsaa/transfers`, `/juniors/rankings`, `/juniors/tour`, `/tools/junior-setup` | Juniors |
| `/juniors/tournament` | From Junior tour |
| Every other `/jhsaa/...` page | From High school, by its section rail |
| `/intel`, `/intel/teams`, `/intel/architect`, `/intel/lineups`, `/intel/underplaced`, `/intel/scholarships`, `/data` | Analytics |
| `/gtt`, `/gtt/schedule`, `/gtt/leaders`, `/gtt/draft`, `/gtt/alumni`, `/gtt/hall-of-fame` | Pro tour |
| `/gtt/dual/<id>`, `/gtt/franchise/<id>`, `/gtt/player/<id>` | From the pro tour pages |
| `/search`, `/editor`, `/dual`, `/dual/run`, `/bracket`, `/clinch/`, `/clinch/manage`, `/research/export` | Tools |
| `/jhsaa-lab` | The high school game's Seasons entry |

## Pages that show one part at a time

Six pages held several pages' worth. Each now shows one part, with the
switch in the same place every time, and every view has its own address so
Back returns to it. Heights are at the desktop window, 1220 by 752.

| Page | What was wrong | Now | Before | After |
| --- | --- | --- | --- | --- |
| High school coaches | One table of every program, filtered in the browser | Fifty a page; search, tier and class narrow it on the server, and the search reaches every program | 50,023 px | 3,041 px |
| High school schools | Every county, class or letter stacked down the page | One county, class or letter at a time from a list. The search box still finds any program in the association. In the class grouping the class row at the top is the switch. "All programs" is the last choice in the list | 40,447 px | 2,453 px |
| Transfer targets | It had a pager and printed every row anyway | The pager's fifty rows | 33,954 px | 3,066 px |
| High school programs | The explorer drew all 1,002 rows before any filter | Draws fifty, with Show 50 more and Show all. Filters, sort, grouping and Select all still act on every match | 33,775 px | 2,378 px |
| Guide | 26 chapters on one page, in a window with no find-on-page | The contents list, then one chapter, then Previous and Next. Links into the guide land on their heading. "The whole guide on one page" is the last entry | 20,354 px | 2,762 px |
| A recruit | Recruitment, junior results and the whole match record stacked | Three views: Recruitment, Junior results, Match record (fifty a page) | 12,165 px | 3,133 to 3,993 px |

A page that is one table of fifty rows (Rankings, the recruiting board,
staff search, the Analytics lists) runs about 3,000 px and was left whole.
It answers one question, and cutting it would break the comparison.

## The high school section's own rows

The section keeps its own rows under the bar: the class row, the tabs, and a
sub-rail for a tab that has several views. At the desktop window the tabs
wrapped to a second line, and the History sub-rail broke every label in two.

| Row | Before | Now |
| --- | --- | --- |
| Tabs | 15, on two lines | 11, on one line, ending at 910 px of 1,180 |
| Players, Mismatches, Lineup Lab, Cohorts | Four tabs | One Players tab with a sub-rail: All players, Mismatches, Lineup Lab, Cohorts |
| Realism | A tab | On the Rankings sub-rail as Scoreline realism, beside Flight efficiency |
| History sub-rail | 11 entries, each label on two lines | One line. Three labels are shorter: Alumni, Repeat champions, Retired |
| History tab on Program wins and Career wins | Not marked | Marked |

A sub-rail label no longer breaks inside itself at any width. Under 1,180 px
of room the rail wraps as a whole.

## How you move

- Back returns to the actual previous page, with its filters, sort and page
  number, because every view has its own address.
- Opening a team, a player or a past season never moves the season.
- The play button is the only thing that moves the season. After it runs you
  are on the page you pressed it from, a week later.
- When the season stops for a review, the play button opens the review. On
  the review page it is the step that finishes it (Commit portal), so the
  button never points at the page you are on. The high school
  reclassification and rising-freshman reviews end in one of two choices,
  so their pages keep their own Commit and Dismiss and the bar shows none.
- Switching the division keeps the page and its filters.
- A page that is not there (a player who graduated, a league not yet
  started) shows a short message inside the bar, with Back. A pro tour page
  opened before a pro league exists goes to the pro tour overview, which
  starts one.

## What each state shows

| State | What you see |
| --- | --- |
| No save yet | Back, Forward, the mark and the Game menu. No picker, date or play button. |
| A save, watching only | Every menu but My team. |
| A save with a coached team | Every menu. My team opens on its own division whatever the picker says. |
| The season is held on a review | The play button names the review and opens it. |
| On the fall portal during its week | The play button reads Commit portal. |
| A long step is running | The waiting screen, which names the step and counts the seconds. |
| The fall portal outside its week | A record: the moves made and who signed. No Add, Sign or Commit. |
| The preseason portal after week 0 | The committed moves, or the slate if it was never committed. |
| No pro league yet | Pro tour pages open the overview. |
| The page is not in the game | A message inside the bar, Back, and a link to the season overview. |
| A window under 1,000 px wide | The menus fold behind Menu and open as one list. |

## A worked example

It is week 6 and the play button reads Review fall portal. You press it.
The slate is at the top; the pro free agents follow. You click a riser to
look at him: his page opens with the bar still there. Back returns to the
slate on the same page of moves. The button now reads Commit portal. You
press it and the regular season starts. You open Season, then Standings,
pick the ACC, click a team, then a player. Back, Back returns to the ACC.
You press Advance week: the ACC table is still in front of you, a week
later. You open Tools, then Search, find a player, and Back twice returns
you to the standings.

## Checked, and not checked

Checked in a browser at the desktop window's size: every menu at 1440, 1220,
1000 and 800 px wide; Back, Forward, Alt+Left, Escape and moving along the
bar; the portal committed from the bar and two weeks advanced; the bar before
a save exists and in the high school game. The Scrumptious layout checker
ran on the season overview and the fall portal at 31 widths from 320 to
1,600: no sideways scroll, no arrows, no small targets in the bar, no
contrast failures in the bar.

The six split pages were opened in every view and measured; the directory's
switch, its search across every program, the class row, the guide's chapter
links and Back, and the explorer's Show more and Select all were driven in a
browser. The checker found no sideways scroll on four of them at 25 widths.

Not checked: the packaged window itself on a Mac or on Windows. A year
rollover, the awards step and the cups were not played through. The high
school game was opened on an empty save only.

## Open questions for Ron

1. **Dashboard and Season overview.** Both answer "where do things stand".
   They are kept as two entries. Should one go, or should the title screen's
   Continue open the Season overview?
2. **Staying on the page after a step.** The play button used to send you to
   the all-divisions page every time. It now leaves you where you were. Say
   if you want the old landing back.
3. **Commit from the bar.** On the fall portal the bar's button commits the
   slate in one click, the same as the page's own button.
4. **The preseason portal after week 0** can still be edited and committed
   if it never was. Its moves are plain roster moves, the same as the
   editor's, so it was left as it is.
5. **The Clinch Report** is a separate site with no bar. Its only way back
   is its own Rebuild link.
6. **The checker's findings in the pages**, left alone: text fields on the
   fall portal have edges at 1.6 to 1 against the page (3 to 1 is the mark),
   one team crest has white on gold at 3.8 to 1, and every other page still
   draws a small triangle on its drop-down lists.
7. **Where Realism sits.** It is an engine check more than a ranking. It is
   on the Rankings sub-rail because that rail already holds the other
   result-against-expectation page. Say if it belongs under Programs.
8. **Three shorter History labels** (Alumni, Repeat champions, Retired) are
   what keep that rail on one line. The alternative is two lines.
9. **The class row on pages it does not affect** (Coaches no longer shows
   it). Other class-blind pages still carry it as the section's memory.
