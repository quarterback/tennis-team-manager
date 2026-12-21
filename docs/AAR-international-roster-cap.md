# International roster cap (owner request 2026-12)

## Why
The Protect College Sports Act (passed the Senate 71-27 in December 2026) limits each
team's roster to 20% international athletes (not a US citizen, national or green-card
holder), rounded down, at least one for small rosters, with no grandfathering in the
text as reported. Tennis is the sport hit hardest. The owner wanted to test the claim
that programs fold because "nobody will play there" against the view that programs
simply take weaker kids. The cap is a per-save switch with an editable size, not a
blanket rule.

## What it does
- `worldconfig.intl_cap_enabled()` / `intl_cap_share()` (default off, 20%);
  `active_intl_cap()` returns the share or None. The World page pill toggles it and,
  when on, a number field sets the percent (`POST /world/intl-cap`, fields `on`, `pct`).
- `ncaa.intl_limit(size, share)` = floor(share × size), never below 1 while share > 0.
  `ncaa.cap_admits(roster, player, share)` is the one per-player gate.
- Gated pipelines: recruiting drip and decommits (`_recruit_market` → `intl_room`,
  `_intl_avail` subtracts internationals already signed), year-end `transfer_portal`
  (incremental counts), fall portal `_FPPlanner.deny`, coach-carousel followers,
  `_normalize` surplus placement, `assign_pool_walkons`, `refill_walkons`.
- `world.enforce_intl_cap` runs in `finalize_rollover` after `_normalize` and before the
  walk-on fills. A roster over the limit keeps its best internationals (a medical
  redshirt first) and releases the rest; each released player goes to the best-prestige
  program in their division with a seat and international room, else one down, else one
  up, else leaves the sim. The rollover summary carries `intl_cap_released / relocated /
  departed / sample`.
- The limit is read against `max(roster, lineup floor)`: cutting internationals shrinks
  a roster, and `refill_walkons` then tops it to the floor with Americans.

## Fixed along the way
`refill_walkons` drew names from `worldconfig.region_weights()`, which omits `us` by
contract, so every auto-generated walk-on (D3/D4 depth and every division's lineup-floor
fill) came out international. It now uses `full_region_weights()`. This changes D3/D4
walk-on nationality with the cap off too.

## Measured (year-0 base rosters, cap 20%, one compliance pass)
Men: 2,676 internationals released, all leaving the sim (year-0 rosters are full, so
nobody has a seat). D1 47.4% → 23.1% international before the floor fill, D2 42.1% →
16.1%, D3 15.8% → 12.0%, D4 11.6% → 9.7%. Women: 1,680 released; D1 34.9% → 18.9%.
At a real rollover, graduation and signings set how many seats are open.

## Not modelled
Programs never close, so the sim can show talent dilution but not folding. Green-card
holders aren't distinguished from other non-US players. There's no phase-in date: the
cap applies from the next signing and the next rollover after it's switched on.

## Addendum: US territories are not international (owner correction 2026-12)

Puerto Rico, the US Virgin Islands, Guam, American Samoa and the Northern Mariana
Islands are American for the cap and the service academies. The recruit board
already wrote territory kids as `US` + a territory flag, but two name mixes still
emit the bare code (Puerto Rico is 13% of the Latin America draw, American Samoa
6% of Pacific Islands), so those players fell through `is_domestic_player`. On a
year-0 world that was 7 Puerto Ricans and 15 American Samoans counted as
international (107 other territory players were already fine). The check now
treats `ncaa.US_TERRITORIES` as domestic in either shape, and the cap's walk-on
swap uses the same set.
