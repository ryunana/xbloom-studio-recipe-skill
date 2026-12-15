---
name: xbloom-studio-recipe
description: Generate device-constrained xBloom Studio App recipes (hot or flash-brew iced) from coffee-bean parameters, with C40 conversion, roast-age degassing, RO-water compensation and five-symptom one-variable troubleshooting; then load and brew the reviewed recipe on a real machine over local Bluetooth.
license: MIT
metadata:
  version: 1.4.10
  author: chengway.wang
  platforms: [macos, linux, windows]
  tags: [coffee, xbloom, xbloom-studio, brewing, recipe, pourover, iced-coffee, bluetooth]
  compatibility: [agent-skills, skill-md]
  related_skills: []
---

# xBloom Studio Recipe Engineer

## Overview

Use this skill to turn coffee bean information into a complete, directly executable xBloom Studio recipe for the xBloom Coffee App / Copilot 创作模式. The output must respect real xBloom Studio constraints, prioritize flavor accuracy and repeatability, and avoid obvious over-extraction, hollow extraction, slow drawdown, or machine `WAIT` / overflow problems.

The user usually provides some or all of:

- Origin / farm / producer
- Variety
- Process
- Altitude
- Roast level
- Roast date / rest age
- Flavor notes
- User preference
- Drinking style
- Optional previous grinder reference such as C40 clicks

When bean flavor notes conflict with the user's preference, prioritize the user's preference.

## When to Use

Use this skill when the user asks for:

- A xBloom Studio brew recipe (hot pour-over or Japanese flash-brew iced coffee)
- xBloom App parameters
- Omni Dripper / xBloom original dripper recipe design; V60 01 and other drippers (experimental)
- Conversion from C40 clicks to xBloom Studio grind setting
- Dial-in advice for xBloom Studio: sour, bitter/astringent, sour-and-bitter channeling, watery/low-TDS without sourness or bitterness, muted, clogging, or `WAIT`
- A reusable recipe template for a given coffee bean
- Offline preview of a reviewed recipe, encoded into the frames the machine reads
- Brewing that recipe on the machine over this computer's own Bluetooth, when the
  machine is in reach; connection check, load, start, pause and stop
- Reading the machine's own state: serial, firmware, mode, grind setting, live weight
- Passive listening: `listen` records every notification the machine emits while
  you operate it by hand — for mapping screen states (`WAIT`, pause, sleep) to codes

Do not use this for espresso recipes unless the user explicitly wants to use the xBloom grinder as a standalone grinder. This skill is for xBloom Studio automated pour-over / Copilot recipes.

## From recipe to a real cup

Recipe generation is still the default. When the user actually wants the coffee
brewed, follow this order and nothing else. Read
[references/bluetooth-bridge.md](references/bluetooth-bridge.md) and
[references/device-facts.md](references/device-facts.md) first.

1. **Generate the recipe** using the bean rules below, for the brewer chosen in
   [Choosing the brewer](#choosing-the-brewer).
2. **Write it to `recipes/current.json`** in the exact JSON shape of
   `examples/ethiopia-duwancho.recipe.json` (plus optional top-level `"brewer"` when
   non-Omni, and optional top-level `"iceGrams"` for flash-brew iced recipes where
   `grandWater` holds only the hot water dispensed by the machine; omit `"iceGrams"`
   entirely for hot brews — never write `"iceGrams": 0`). Never invent
   other fields. This file is the user's own and is git-ignored (`recipes/*.json`);
   it does not exist on a fresh install, so create it. To keep a recipe the user
   likes, also save it as `recipes/<name>.json`. Never edit the example to hold a
   user's recipe.
3. **Check the computer before promising anything**:
   `python3 scripts/xbloom_brew.py check --recipe recipes/current.json`.
   This answers three separate questions and reports them in plain language:
   does this computer have Bluetooth at all, is it switched on, and is this
   program allowed to use it. It also prints the five-line readiness list.
   If it comes back unavailable, relay the fix it printed and **stop** — do not
   attempt `load` or `start`. Point out that recipe generation still works
   without any Bluetooth, so the person is not blocked.
4. **Validate and show it**: `python3 scripts/xbloom_brew.py brew --recipe recipes/current.json` prints the fingerprint, the
   dose, the water, the grind, the RPM and every frame that will be sent. It does
   not touch Bluetooth. Show this to the user and get their go-ahead.
5. **Load only**: `python3 scripts/xbloom_brew.py brew --recipe recipes/current.json --load`
   connects, shakes hands, sends dose + cup range + recipe, and stops before the
   execute frame. Nothing is brewed.
6. **Brew**: `python3 scripts/xbloom_brew.py brew --recipe recipes/current.json --start`
   adds the execute frame after a 3-second warning, then watches every pour stage, pump
   stop (`40511` / `40512`), and live scale (`20501`) drawdown until the cup weight
   settles. For an experimental brewer it refuses and prints a
   checklist instead; see [Choosing the brewer](#choosing-the-brewer).

## Choosing the brewer

The machine only knows a cup type; the physical dripper is ours to track. Three choices:

| Brewer | JSON | Status |
|---|---|---|
| Omni (original) | `"cupType": "xdripper"`, `brewer` omitted or `{"id": "omni"}` | Verified on hardware by this project |
| V60 01 | `"cupType": "other"`, `"brewer": {"id": "v60-01"}` | Experimental |
| Any other dripper | `"cupType": "other"`, `"brewer": {"id": "other", "name": "Kalita Wave 155"}` | Experimental |

**Remember the last one; ask only when it is unknown.** Before writing a new recipe,
read the existing `recipes/current.json`: reuse its `brewer` (no `brewer` = Omni). Ask
which dripper they use only when that file does not exist yet, or when the user says
they switched. Always state the brewer in the recipe summary you show, so a wrong
assumption gets corrected before brewing. For "other", record what they called it in
`name`; never map an unknown dripper to Omni or V60.

**Recipe design.** Every machine limit in this file still applies unchanged (dose,
grind, RPM, flow, temperature, pause). What changes:

- The "flat-bottom, don't centre-pour" guidance in Pour Pattern Strategy is Omni-specific.
  On a conical dripper such as V60, Center and Spiral pours are both normal.
- **Pouring radius is a machine-global setting, not a per-recipe field.** In the official
  xBloom App (`Machine Detail Page → Advance Features → Set pouring radius`), the user
  can calibrate the maximum spout radius, but the recipe frame (`8001`/`8004`) carries
  no radius byte. If the user keeps a narrower or conical dripper (V60 01, Kalita 155)
  permanently calibrated in the App, both `Spiral` and `Circular` work normally; if they
  alternate with the wider Omni without re-adjusting the App radius, prefer `Center` and
  `Spiral` and avoid `Circular` on low-dose (`12-15 g`) conical beds so the outer ring
  does not pour directly onto bare filter ribs (bypass) or outside the rim.
- Vibration was characterised on the Omni; its effect in other drippers is unverified.
  Keep it to the bloom unless the user asks.
- Drawdown differs by dripper. Thick-paper brewers such as Chemex filter slower (often
  4-5 min); start `4-6` xBloom grind steps coarser than the Omni baseline for the same
  bean to avoid stalling or `WAIT`, then dial in one variable at a time.
- Do not invent dimensions, capacities or adapter compatibility for any dripper.

**Hardware.** Loading works the same for every brewer. For V60 01 and "other",
`--start` refuses until `--experimental-ok` is added, and prints a short physical
checklist (dripper seated under the outlet, nothing touching the machine body, the
cup below fits the full brew, and pouring radius reduced in the official App if the
dripper mouth is narrower than the Omni). Relay that checklist, get the user's explicit yes,
and only then add the flag — never add it on your own. Cup-type frame: Omni sends
`110/90`, Other sends `200/80` (see device-facts §8). After the brew, pass on the
feedback link the script prints; results on experimental drippers are how they
become verified. A `WAIT` on an experimental dripper is worth reporting there too.

The person you are helping will almost never type a command. They will say "brew me a
cup" and expect you to do the rest. So do not hand them a shell script to double-click:
run these steps yourself, report progress in plain language, and only ask them to do
the physical things — put the filter in, weigh the beans, place the cup.

Everything above runs through `python3 scripts/xbloom_brew.py`. On Windows that is
`python`, and `scripts/brew.sh` is not available (it needs bash) — call the Python
entry point directly.

Before the very first run on any new machine, run `check` — it tells you whether the
computer can use Bluetooth at all, instead of you guessing. Then say the things that
cause most of the "it doesn't work" reports:

- The computer needs a Bluetooth library: `python3 -m pip install bleak`.
  Without it, recipe generation still runs; only the machine link is unavailable.
- Only one device can hold the machine at a time. If the official phone app is
  connected, the computer cannot see or reach it — quit the app first.
- **Permission belongs to the program, not the user.** Working from a terminal but
  failing inside an app means both need their own grant, and the system only asks
  once — after a refusal it stays refused until someone opens the switch by hand.
  Desktop machines often have no Bluetooth hardware at all; say so plainly and
  offer the manual path in the official app rather than leaving them stuck.

Rules that are not negotiable, each backed by a capture or the firmware:

- The machine ignores every command until it receives the `8100` handshake; a
  successful write is not evidence that anything was read.
- Writes must be Write-Without-Response (`xbloom_brew.py` already does this).
- Recipe frames must use the **type-1** container (`58 01 01` + raw bytes). A type-2
  frame is silently dropped: no echo, no error. This was confirmed on hardware.
- The machine must be in **Pro mode** to accept `8102` / `8104` / the recipe frame.
  Auto mode ignores them. Switching requires `8022` then `8017` first, or the
  mode command does nothing.
- The `8102` dose frame must be sent. Without it the firmware cannot pass its
  recipe gate and will silently keep the **previous** grind size.
- The recipe blob's last byte is the brew ratio ×10, not total water.
- A refused command answers with its own code, exactly like an accepted one.
  Decode the 3-byte refusal bitfield before claiming success.
- `40511` vs `40512` (`RD_ENJOY`), verified end-to-end on firmware V12.0D.400
  (2026-12-14, #6, #27, #29): `40511` fires the instant the water pump finishes
  dispensing `grandWater` — while 50–100 g of coffee is still draining through the
  dripper — whereas `40512` (`RD_ENJOY`) fires **after tail drawdown finishes** and the
  built-in scale (`20501`) stabilizes for ~2.5 seconds (e.g. `61.4 s` after `40511` on
  a 15 g / 240 ml Omni brew; earlier 8-second post-`40511` disconnects and zero-coffee
  water runs missed `40512` for that reason). When live scale telemetry (`20501`) is
  active, `xbloom_brew.py brew --start` keeps listening past `40511` until `40512`
  arrives on a settled scale (or the `6 s` `<= 0.3 g` scale plateau / early cup removal
  / timeout fallback triggers if `40512` is lost over weak BLE). Always treat "all pour
  stages seen plus pump stop / drawdown settlement" as a finished cup — never tell the
  person it failed when the water already went through.
- Machine-state codes, mapped on hardware 2026-11-09 (#17) and 30fps video 2026-12-03 (#25): `9010`/`9011` = the
  person pressed pause/resume on the machine; `40515`→`40516` = the machine entered and
  exited `WAIT` on its own (`40515` switches the screen readout to `WAIT` and stops the
  pump when retained dripper liquid `dispensed_ml − scale_g` crosses `8104` `theMax`;
  `40529` fires mid-`WAIT` once that delta drops back across `theMax` or a vessel touches
  the scale while the screen stays on `WAIT`; `40516` restores the volume readout and
  resumes pouring); `40517` = idling alert (`+BEANS`);
  `40522` = `+WATER` (mid-brew water shortage freezes `40523` at the exact µL dispensed and
  holds the active brew task in memory: after refilling/reconnecting water, pressing once
  dismisses the `+WATER` alert back to the suspended task page, and **clicking the
  right-hand button on that page resumes pouring** the exact remaining ml to `grandWater` —
  do not resend `brew --start` or it will either fail `8102` while suspended or re-grind
  from scratch, #31); `40513` = wrap-up after an aborted-from-pause brew or when the
  done screen is dismissed by button (removing the cup does not emit it). A `40513`
  while a brew is still being awaited means the brew was aborted — stop waiting.
  Panel/scale codes (#19): `9002` = enter scale mode, `9008` = exit to home,
  `9007` = tare. Panel/grind codes (#21): `9000` = enter grind mode (payload =
  current [size, rpm]), `9004` = exit to home, `8105` = confirm grind size
  (payload = size + 30), `8106` = confirm rpm (payload = rpm); grind stages
  `40526` start, `40506` running, `40507` stage finished (fires on success too).
  `8023` payload is the current screen id (1 home, 2 grind, 4/5 scale, 6/7
  grind-size/rpm sub-pages).
  Telemetry semantics verified on hardware: `40523` = cumulative
  dispensed water in µL (pauses freeze it, resumes continue exactly), `20501` =
  tared lower-vessel scale reading in grams (matches the panel in scale mode, climbs
  continuously as liquid drips into the server during a brew, and keeps streaming after
  `40511` pump stop until tail drawdown finishes).
- Never retry a sent command automatically. On timeout, look at the machine first.
- **Every brew record carries a notification timeline** (`timeline` in `runs/*.json`:
  seconds since the brew started, code, raw bytes; weight/volume telemetry thinned to
  one per second). `timeline_unknown_codes` lists codes this skill does not recognise.
  When the user reports something the script never mentioned — a `WAIT` on screen, a
  missing finish signal — ask roughly **when** they saw it (minutes:seconds) and look
  at that moment in the latest record before guessing. Do not tell the user the code
  numbers; say what happened. If an unknown code lines up with what they saw, report it
  on the open GitHub issue (#13 for WAIT, #6 for the finish signal) with the record.
- **To watch outside a brew, use `listen`:** `xbloom_brew.py listen --seconds 300`
  connects, sends nothing, and writes every notification — including ones during
  panel operations, pause, sleep/wake — into `runs/*-listen.json`. During a brew use
  `brew --start` instead: its timeline already records the same stream. Silence is a
  valid result: if the screen showed `WAIT` but the record has nothing at that time,
  the machine never sent it and the search must look elsewhere.

Practical notes:

- Close the official phone app first; only one BLE host at a time.
- The process running these scripts needs Bluetooth permission. macOS kills an
  unauthorized process outright instead of raising an error, so `brew.sh` probes
  first and prints how to fix it. Running it from the user's own terminal is the
  simplest fix.
- If the user only asked for a recipe or a preview, stop after step 3.

This release has software-level verification (frames byte-match five captures)
and a working transport, but no accepted real-machine brew record yet. Say so
when the user asks whether it has been proven on hardware.


## Talking to someone who is not technical

Most people who use this skill will never read a command code. Everything the agent
says while preparing, brewing and troubleshooting has to be everyday language.

- Never show protocol codes (`8104`, `40512`, `-91 dBm`, "MTU", "ACK", "帧") unless
  the person asks for diagnostics or ran with `--verbose`. The tool already keeps
  them behind that flag; keep them out of your own prose too.
- Before brewing, give the five-line checklist: filter in, dose weighed, cup placed
  and centred (for iced brews, weigh the ice into a >350 ml server first and place it
  before starting — never move it mid-brew), water ready, phone app closed. One minute,
  no jargon.
- During the brew, narrate by what is happening, not by code: "第 2 段：65 毫升，94 度".
- When something fails, say what to DO next, not what broke. "找不到咖啡机" is
  useless; "把手机上的 App 关掉，它在占着连接" is actionable.
- Pre-empt the two questions everyone asks afterwards: why the cup or live scale
  reading weighs less than the water number (coffee grounds retain roughly `2×` dose
  in water, hot water is lighter — 240 ml ≈ 231 g — and the built-in scale has a
  hot-liquid offset; for iced brews, expected total weight is roughly
  `hot_water × 0.9634 + ice_grams`, and tell them to swirl the ice rather than saying
  "it's hot, let it cool"), and what to say about
  taste (one word is enough).
- **Taste feedback is optional by design.** A shared install will rarely get it. The
  run log keeps machine-side evidence instead — parameters, stage count, duration,
  mode before and after — so the record still means something without an interview.


## Saving a recipe to the A/B/C presets (only when asked)

Do **not** bring this up. After a brew, say nothing about presets. The default is
that a brewed recipe lives in the recipe file and is gone from the machine once the
cup is done — that is expected, not a gap to fill.

Only act when the person asks to keep a recipe on the machine. Then, before writing:

- Say it in their words: "Auto" is **自动模式（A/B/C 三个预设）**, "Pro" is **专业模式**.
  Never say "Auto/Pro" to them.
- State the trade-off plainly, because it cannot be undone: the machine accepts
  preset writes **only as a batch of all three** (A, B, C back to back — one slot
  alone leaves it stuck on a save state showing RETRY), and it **cannot read its
  current presets back**. Whatever is in A and C is overwritten and cannot be backed
  up first.
- Run `save-slots` without `--yes` first so they see what would change; use `--yes`
  only after they accept that A and C go with it.

If they hesitate, drop it. A recipe brewed today is not worth replacing the presets
they use every morning.

## Where each number comes from

This file mixes two kinds of claims: values from public sources, and values measured
on a real machine. Everything in `references/device-facts.md` §11 is measured, and it
overrides the earlier sections where they disagree. When you quote a limit to a user,
know which kind it is; if the two conflict, say so instead of silently choosing.

## Hard Device Constraints

Treat these as hard limits unless the user explicitly says they are using a different xBloom firmware/app version.

### Machine and defaults

- Machine: xBloom Studio
- Target mode: Copilot / App custom recipe, unless user asks Auto Mode or Freesolo
- Default brewer: xBloom Omni Dripper / original xBloom dripper (others: see Choosing the brewer)
- Default water: RO water if user does not specify otherwise
- Default dose: 15 g
- Default total water: 240 ml
- Default ratio: 1:16
- App-safe dose: 5-18 g
- Omni Dripper 2 recommended dose range: 5-18 g
- App-created recipes can be saved; machine Auto Mode can store 3 preset recipes.

### Grinder

- xBloom Studio grind size range: 1-80
- Larger number = coarser grind
- 80 stepped settings; about 18.75 μm per step
- RPM range: 60-120 RPM, 10 RPM increments only
- Official/manual guidance: 1 is fine for espresso-like grinding; 80 is coarse for French press / cold brew

### Pouring / brewer

- Flow rate: 3.0-3.5 ml/s, usually 0.1 ml/s increments
- Pour pattern choices:
  - Center / Centered / 中心
  - Spiral / 螺旋
  - Circular / 环绕
- Per pour step fields:
  - Volume in ml
  - Display temperature
  - Flow rate
  - Pour pattern
  - Vibration before: ON/OFF
  - Vibration after: ON/OFF
  - Pause / dwell after pour: 0-59 s for conservative App-compatible recipes
- Freesolo brewer mode supports up to 500 ml water, but App coffee recipes should keep all pour volumes aligned to the target beverage.
- Official temperature capability: numeric 40-95°C, plus the two sentinels RT (stored as 20) and BP (stored as 98). 98 is a sentinel, not a normal setpoint. Nucleus user testing notes BP behaves closer to about 95-98°C, not guaranteed 100°C at the coffee bed.

### Scale / vessel

- Scale max: 2000 g
- Scale resolution: 0.1 g from 0.5-1000 g; 1 g from 1000-2000 g
- The receiving vessel sits directly **under the dripper**, on the built-in scale, >300 ml capacity and <=100-105 mm height.
- Do not place the cup tight against the machine wall; it can interfere with weight sensing and trigger overflow protection / WAIT.

Measured on hardware, and easy to misread as a bad recipe:

- Hot water is about 0.9634 g/ml at 93°C, so a 240 ml target weighs roughly 231 g in the cup. A cup that looks light is usually arithmetic, not under-extraction.
- The built-in scale reads about 15-19 g high on hot liquid, a fixed offset rather than a proportional one. Never use its number to judge delivered water.
- In **tank mode** the reservoir runs dry mid-brew above roughly 500 ml (machine reports `40522`). Keep totals at or below 500 ml, or tell the user to refill before starting. A machine plumbed to a water line has no such limit.
- The water-level byte in the machine-info frame is **always 0 on a plumbed machine** (no float sensor). Do not read it as "no water" there — check the source byte first.

Full protocol and hardware evidence, with sources, lives in
[references/device-facts.md](references/device-facts.md).

## C40 to xBloom Studio Grind Conversion

If the user provides C40 clicks, convert to xBloom Studio grind setting before recipe design. Use the official xBloom conversion table below. Interpolate linearly between anchor points and round to the nearest whole xBloom setting, then adjust by bean logic if needed.

| Approx particle | xBloom Studio | xBloom Original | C40 clicks | Description |
|---:|---:|---:|---:|---|
| 300 μm | 1 | / | 11 | Fine |
| 400 μm | 10 | / | 15 | Medium Fine |
| 500 μm | 20 | / | 18 | Medium Fine |
| 600 μm | 30 | / | 22 | Medium |
| 700 μm | 41 | 1 | 26 | Medium |
| 800 μm | 50 | 10 | 30 | Medium-Coarse |
| 900 μm | 60 | 20 | 33 | Medium-Coarse |
| 1000 μm | 70 | 30 | 36 | Medium-Coarse |
| 1100 μm | 80 | / | 40 | Coarse |

Important anchors:

- C40 30 ≈ xBloom 50
- C40 33 ≈ xBloom 60
- C40 36 ≈ xBloom 70
- C40 40 ≈ xBloom 80
- xBloom 54-60 ≈ roughly C40 31-33

If a user says "I normally use C40 30", start around xBloom 50, then adjust:

- RO water + light roast: 48-50
- balanced medium roast: 50-54
- darker or bitter-prone coffee: 54-58

## Grind Strategy

Do not treat 54-60 as the only pour-over range. It is a stable sweet zone, not a universal rule.

Use these starting ranges:

| Coffee / target | Initial xBloom grind |
|---|---:|
| Very light roast, high density, washed, floral/fruit clarity | 46-52 |
| Light-medium roast, balanced sweetness | 52-58 |
| Medium roast, nut/caramel/stable daily cup | 56-62 |
| Medium-dark / dark roast, low-acid, avoid bitterness | 62-68 |
| Natural / anaerobic / fermentation-heavy / astringency-prone | 52-60 |
| Standout-style high-expression natural coffee | 40-46 when deliberately chasing acidity and separation |
| Official Auto Mode coarse-safe style | 63-68 |

External grind references:

- Honest Coffee Guide lists xBloom Studio V60 around 21-47, pour-over around 22-68, French press around 47-80.
- Nucleus Coffee reports most filter recipes stay around 30-60.
- Standout Coffee's Papayo natural case dialed a double-bloom recipe around 46 → 40 → 42 → 44; 40 became more extracted but astringent, while 44 tasted best. This supports 2-step grind changes and trusting taste over highest TDS/EY.

### Five-symptom one-variable dial-in

Extraction yield ($\text{EY}$) and brew strength ($\text{TDS}$) are governed by different knobs ($\text{EY} \approx \text{TDS} \times \text{Ratio}$): grind, temperature, dwell, and agitation move extraction yield, while brew ratio moves concentration. Always change **one variable at a time**; use 2 xBloom grind steps as the default grind adjustment unit:

- **Sour / sharp / hollow, lacking sweetness (under-extraction, low EY)**: 2 steps finer (if already fine or slow-draining, add `5-6 s` to bloom dwell instead).
- **Bitter / astringent / tongue-drying (over-extraction, high EY)**: 2 steps coarser (if middle/final vibration is ON, turn that OFF first).
- **Both sour AND bitter at the same time (uneven extraction / channeling)**: **Do not touch grind size first.** Fix bed wetting uniformity — change `Center` pours to `Spiral`, or turn bloom-after vibration `ON` (and lengthen bloom dwell if beans are very fresh).
- **Watery / weak body, yet neither sour nor bitter (low TDS or high-water-level wave-filter bypass)**: **Do not grind finer to chase strength** (that pushes EY into bitterness). Tighten the brew ratio instead — e.g. reduce 15 g total water from `240 ml (1:16)` to `225 ml (1:15)` and recalculate **every** pour volume proportionally; or split an oversized single pour so the slurry does not rise high enough to leak directly through clean upper pleats of the 155 wave filter.
- **Good balance, just slightly muted**: 1-2 steps finer or add `4-6 s` bloom dwell, not both in the same step.
- **Slow drawdown / `WAIT` / muddy silt in cup (fines clogging bottom)**: Check cup/brewer setup first, then coarsen grind by 2-4 steps or turn later vibration OFF.

## RPM Strategy

RPM supports 60, 70, 80, 90, 100, 110, 120.

| Target | RPM |
|---|---:|
| Default stable recipe | 90 |
| Clean, bright, sweet, clear | 100-120 |
| Texture, complexity, less sharp acidity | 60-80 |
| Official Auto Mode reference | 120 |
| Dark roast / astringency-prone | 60-90 |

Nucleus Coffee's preliminary observation: lower RPM may yield more texture and complexity; higher RPM may yield more clarity and sweetness. Whole Latte Love notes slower RPMs are often preferable for filter sizes, while faster RPMs work well for espresso. Prefer the taste target over dogma.

## Temperature Strategy

Screen temperature is not the same as slurry / coffee-bed temperature. Assume coffee-bed temperature is roughly 2-4°C lower than display temperature.

Recommended coffee-bed targets:

- Floral / fruit / tea-like: 87-89°C bed → usually 91-93°C display
- Sweet balanced: 88-90°C bed → usually 92-94°C display
- Heavy / dense / high extraction: 90-92°C bed → usually 94-95°C display (or `BP` stored as `98` only for ultra-light competition roasts; `96` and `97` are not valid wire setpoints)

Use display temperatures:

| Coffee / target | Display temp |
|---|---:|
| Very light / high-density washed | 94-95°C |
| Light-medium balanced | 92-94°C |
| Natural / anaerobic / fermentation-heavy | 89-92°C |
| Medium roast nut/caramel | 90-93°C |
| Medium-dark / dark | 86-90°C |
| Iced flash-brew (light / fruity) | 93-95°C (do not drop temp) |
| RO water compensation | +0-1°C only after grind/dwell options (cap numeric at 95°C) |

Avoid large temperature jumps across pours. Default max difference between adjacent pours: 0-2°C. Do not output chaotic sequences such as 88 → 95 → 89 unless there is a specific reason.

## Roast Age / CO₂ Degassing Strategy

Freshly roasted coffee traps significant $\text{CO}_2$ gas that repels water during early wetting; older coffee has already degassed. When the user gives a roast date or rest age, adjust **only the bloom stage** rather than shifting main grind wildly:

| Rest age from roast date | Degassing state | Bloom adjustment (for 15 g dose) |
|---|---|---|
| Very fresh: `< 7 days` (light) or `< 5 days` (medium-dark) | High $\text{CO}_2$ resistance | Bloom water `45-50 ml` (`3.0-3.3×` dose), bloom dwell **`20-28 s`**, bloom-after vibration `ON` to release trapped gas pockets |
| Peak window: `7-28 days` | Normal degassing | Standard bloom `45-50 ml`, bloom dwell `12-16 s` |
| Aged / rested: `> 30 days` | Low gas, staling risk | Keep bloom dwell shorter (**`8-12 s`**) to avoid woody/papery notes; if flat, tighten ratio slightly (`1:15.5`) |

## RO Water Compensation

RO water has low mineral content and can produce lower perceived extraction and amplified acidity. Do not compensate only by raising temperature.

Priority order for RO water under-extraction:

1. Grind 1-2 steps finer.
2. Extend bloom or middle-pour dwell by 3-6 seconds.
3. Use bloom-after vibration ON.
4. Raise display temperature by only 1°C if needed.

When designing a recipe for RO water, bias slightly finer and/or slightly longer dwell than for moderately mineralized water.

## Pour Pattern Strategy

xBloom Studio / Omni Dripper is a flat-bottom brewer paired with 155 pleated wave filters: bed depth is uniform from center to edge rather than a deep cone, and hydraulic resistance is cushioned by the flat multi-hole base. Do not design it like a V60 with all center pouring.

Pattern guidelines:

- Bloom: Spiral or Center
- Main pour: Spiral
- Finish: Circular or Spiral
- Avoid all steps Center on the Omni: punching a thin flat bed in one spot drills a central channel (sour + bitter at once), unless the user explicitly wants very gentle low-agitation center pulsing.
- Use Circular on the Omni to sweep the uniform outer bed and boost sweetness, but avoid overusing it on slow-filtering, fine-heavy, or astringency-prone coffees. Keep individual pour volumes moderate so slurry height does not flood high up the clean wave-filter pleats and bypass the coffee bed.

## Agitation / Vibration Strategy

Agitation can be applied before and/or after each pour. It moves the Omni Dripper side-to-side. It helps flatten the bed and can move fines; it is not a generic "make extraction better" button.

Default:

- Bloom before: OFF
- Bloom after: ON
- Later pour vibration: OFF

Use more agitation only with a clear reason:

| Situation | Vibration strategy |
|---|---|
| Light high-density washed, needs more extraction | Bloom after ON; optional one middle after ON |
| Balanced recipe | Bloom after ON only |
| Natural / anaerobic / heavy fermentation | Bloom after ON or all OFF |
| Dark roast | Usually all OFF or bloom after ON only |
| Slow drawdown / WAIT / clogging | Turn later vibration OFF; if needed all OFF |
| Bitter/astringent | Remove middle/final vibration before changing multiple variables |

## Recipe Archetypes

Choose the minimum effective pour count: 3-5 pours allowed; default 3. Use 4 for complex/high-density coffees or official-style repeatability. Use 5 only when clearly justified, such as double bloom for a competition-style floral/natural coffee.

When a coffee belongs to more than one archetype, combine them by priority:

1. User preference / drinking target
2. Roast level and density
3. Process risk: natural/anaerobic/fermentation-heavy
4. Water chemistry, especially RO water
5. Official coarse-safe baseline

For example, an Ethiopian natural 74158 with floral, berry, citrus, stone fruit, and green mango notes is both "floral/fruit clarity" and "natural/fermentation-control". Do not over-restrict it to the low-temperature natural template. Use a controlled expressive profile: medium-fine grind, moderate-high display temperature, high-ish RPM for clarity, limited vibration, and 4 pours only if needed for layering.

### A. Standard stable recipe

Use for most specialty coffees and when user preference is not extreme.

- Dose: 15 g
- Water: 240 ml
- Ratio: 1:16
- Grind: 52-60
- RPM: 90-120
- 3 or 4 pours
- Bloom flow 3.0; main flow 3.5
- Bloom after vibration ON; later OFF

Good 3-pour skeletons:

- 45 / 105 / 90 ml
- 50 / 100 / 90 ml

Good 4-pour skeleton:

- 50 / 70 / 65 / 55 ml

### B. Floral / fruit / tea-like clarity

Use for washed, high-altitude, high-density, Geisha, Ethiopian, Kenyan, Panamanian, SL varieties, or user preference for clarity/floral/tea.

- Grind: 46-52
- Display temp: 93-95°C
- Ratio: 1:16-1:16.5
- RPM: 100-120
- 3-4 pours
- Bloom flow 3.0; main flow 3.5
- Bloom after vibration ON; optional one middle after ON if not slow
- Consider double bloom only for competition-like coffees or when explicitly chasing high acidity and layered aromatics.

Good 4-pour skeleton:

- 45 / 65 / 65 / 65 ml

### C. Sweet balanced recipe

Use for light-medium to medium coffees with honey, caramel, nut, chocolate, yellow fruit, or when user wants sweetness and balance.

- Grind: 52-58
- Display temp: 90-94°C
- Ratio: 1:15.5-1:16
- RPM: 90-110
- 3 pours preferred
- Bloom after vibration ON; later OFF

Good 3-pour skeleton:

- 50 / 100 / 90 ml

### D. Heavy / low-bitter / dark roast recipe

Use for medium-dark/dark roasts, chocolate/nut profiles, or users avoiding acidity and bitterness.

- Grind: 60-68
- Display temp: 86-90°C
- Ratio: 1:14.5-1:15.5 unless user requires 1:16
- RPM: 60-90
- 3 pours
- Minimal vibration
- Avoid long final dwell

Good 3-pour skeleton:

- 40 / 110 / 90 ml

### E. Natural / anaerobic / fermentation-control recipe

Use for natural, anaerobic, thermal shock, extended fermentation, yeast/lactic fermentation, winey or boozy coffees.

- Grind: 50-58
- Display temp: 88-92°C for fermentation control; 92-93°C is allowed for high-altitude Ethiopian/natural coffees when the target is floral/berry/citrus clarity and the recipe limits vibration.
- Ratio: 1:15.5-1:16
- RPM: 80-100; use 100-110 when clarity and sweetness are more important than texture.
- 3 pours preferred, 4 max
- Avoid overusing vibration
- Avoid unnecessarily high temperature
- Avoid double bloom unless the user explicitly wants acid-forward light body

### F. Expressive Ethiopian natural / floral berry recipe

Use for Ethiopian or similar high-expression natural coffees with floral, berry, citrus, stone-fruit, tropical fruit, or green-mango notes, especially varieties such as 74110/74112/74158 when the user wants clear fruit rather than heavy fermented body.

- Grind: 48-52
- Display temp: 92-93°C
- Ratio: 1:16
- RPM: 100-110
- 4 pours when the notes include multiple fruit layers; 3 pours if the user prioritizes simplicity or the coffee drains slowly.
- Flow: Bloom 3.0, main pours 3.5
- Pattern: Bloom Spiral, main Spiral, finish Circular
- Vibration: Bloom after ON only; keep later vibration OFF to avoid astringency and WAIT.
- Good 4-pour skeleton: 45 / 65 / 65 / 65 ml

### G. Iced pour-over / Japanese flash-brew recipe (急冷冰手冲)

Use when the user asks for iced pour-over, flash brew, Japanese iced coffee, or a chilled fruit-forward filter cup.

- **Core thermodynamics (concentrated hot brew onto ice)**: Keep total water + ice ratio around `1:15-1:16` (e.g. `15 g` dose → `225-240 g` total), split into **~2/3 machine hot water (`150-165 ml`) + ~1/3 ice pre-placed in the server (`75-85 g`)**.
- **Display temp stays high (`93-95°C` for light/fruity, `90-93°C` for medium, `88-90°C` for dark)**: **Never** drop to `RT (20°C)` or tepid water for iced pour-over. With 1/3 less hot water, contact time is shorter; high temperature restores extraction kinetics and pulls volatile aromatics, which lock in instantly as the hot concentrate (~2.5-2.7% TDS) hits the ice.
- **Grind `2-4` steps finer than the hot baseline for the same bean** (e.g. light floral washed/natural: `44-48` instead of `48-52`; sweet medium: `48-54`).
- **RPM**: `100-110` for bright fruit clarity; `80-90` for sweeter body.
- **3 pours preferred** so total brew time stays controlled (~`1:55-2:25`):
  - `15 g` dose, `150 ml` hot water (`1:10` exact wire ratio) + `75 g` ice (`225 g` / `1:15` total): **`45 / 55 / 50 ml`**
  - `15 g` dose, `165 ml` hot water (`1:11` exact wire ratio) + `75 g` ice (`240 g` / `1:16` total): **`45 / 60 / 60 ml`**
- **Dwell & vibration**: Bloom flow `3.0 ml/s`, bloom-after vibration `ON`, bloom pause `16-20 s` (longer if fresh); 2nd pour flow `3.5 ml/s`, pause `10 s`, vibration `OFF`; 3rd pour flow `3.5 ml/s`, `Circular` (on Omni) or `Spiral`, pause `0 s`, vibration `OFF`.
- **JSON & hardware rules**: Set `"grandWater"` to the **machine hot water only** (e.g. `150` or `165`, encoding exact `ratio_byte` `100` or `110` so the firmware grind gate passes with zero volume rescaling), and include top-level `"iceGrams": 75`. Instruct the user to use a server `>350 ml`, weigh the ice into the server **before** placing it on the scale and starting, and never touch the server mid-brew.

## WAIT / Overflow Avoidance

`WAIT` usually means the machine's overflow protection or weight logic was triggered. Causes include liquid weight in the dripper exceeding a threshold, wrong dripper selection in App, cup touching the machine wall, cup moved during brew, scale tape not removed, or slow drainage.

Recipe-level prevention:

- Do not combine fine grind + high temp + multiple vibrations + long dwell.
- Avoid too many small pours with long pauses.
- Avoid middle/final vibration for fine-heavy or slow-draining coffees.
- For slow filters, increase grind by 2-4 settings before changing temperature.
- Keep receiving vessel >300 ml and <=100-105 mm high.
- Ensure App dripper/cup type matches the actual brewer.

If user reports WAIT:

1. First check physical setup: scale tape removed, cup not touching wall, cup not moved, correct dripper selected.
2. If physical setup is fine, coarsen grind by 2 settings.
3. If it persists, turn middle/final vibration OFF.
4. If it persists, reduce pour count or reduce early water load.

## Output Contract

When generating a recipe, output in Chinese by default. Do not include an explanatory preface or summary if the user requests a strict recipe. Use the exact fields below unless the user asks for a different format.

All values must be executable concrete values, not vague ranges, except the requested micro-adjustment range in the grind field.

Before outputting, silently run a best-practice review:

- Does the recipe match the bean's dominant expression, not just the process label?
- If altitude data conflicts, assume the higher-density / more expressive case for the first recipe, but avoid extreme extraction settings.
- For floral Ethiopian naturals, avoid making the recipe too conservative; 92-93°C display, grind 48-52, RPM 100-110 is often a better first cup than a low-temperature fermentation-control profile.
- If a recipe is intentionally conservative, label it in your internal reasoning and consider whether an expressive version would better match the user request.
- Never claim a recipe is absolute "best" without tasting. Treat it as a best-practice starting point, and make the one-variable correction routes actionable.

If the user asks to check or audit an already generated recipe, answer with a constraint check plus bean-fit review. If it is device-valid but not the best starting point, provide a revised recipe and explain the specific changes concisely.

### Required structure

```markdown
### 1️⃣ 基础参数

* 粉量：15 g
* 总水量：240 ml
* 粉水比：1:16
* 研磨档位：56（可微调区间：54–58）
* 磨豆转速：90 RPM

---

### 2️⃣ 分段注水参数

#### 第 1 段：Bloom

* 水量：50 ml
* 屏显温度：93 ℃
* 流速：3.0 ml/s
* 注水模式：螺旋
* 段前振动：OFF
* 段后振动：ON
* 段后驻留时间：12 s
* 核心风味职责：充分润湿粉床，建立甜感萃取基础，降低 RO 水导致的尖酸

#### 第 2 段：Main Pour

* 水量：100 ml
* 屏显温度：93 ℃
* 流速：3.5 ml/s
* 注水模式：螺旋
* 段前振动：OFF
* 段后振动：OFF
* 段后驻留时间：8 s
* 核心风味职责：提取主体甜感与中段结构

#### 第 3 段：Finish

* 水量：90 ml
* 屏显温度：92 ℃
* 流速：3.5 ml/s
* 注水模式：环绕
* 段前振动：OFF
* 段后振动：OFF
* 段后驻留时间：0 s
* 核心风味职责：补足尾段萃取并保持余韵干净，避免过萃涩感

---

### 3️⃣ 目标总萃取时间

* 目标时间窗口：2:35–3:05
* 时间过短的结果：酸感尖锐，甜感不足，中段空
* 时间过长的结果：尾段苦涩，口腔发干，风味边界变脏

---

### 4️⃣ 理论风味顺序

* 热时前口：...
* 中段主体：...
* 尾段余韵：...
* 冷却后变化：...

---

### 5️⃣ 三条翻车修正路线（只允许改一个变量）

* 偏酸：研磨档位从 56 调至 54
* 偏苦 / 涩：研磨档位从 56 调至 58
* 风味空 / 薄（带尖酸）：第 1 段段后驻留时间从 12 s 调至 18 s（若不酸不苦只是水感淡，则总水量从 240 ml 收至 225 ml 并按比例重算各段）
```

For an iced flash-brew recipe (`Archetype G`), write `总水量` in `1️⃣ 基础参数` explicitly as `150 ml 机内热水 + 75 g 下壶预置冰块（含冰总粉水比 1:15，机内热萃比 1:10）` so the user never enters `225 ml` as machine hot water in the App.

## Generation Checklist

Before finalizing a recipe, verify:

- [ ] Dose is 5-18 g unless explicitly using advanced workaround.
- [ ] For hot brews, total water equals dose × ratio; for iced flash-brews, `grandWater` holds machine hot water only (~2/3 of total) and `grandWater + iceGrams` stays `<= 500`.
- [ ] Sum of all pour volumes exactly equals `grandWater` (machine hot water).
- [ ] Grind is 1-80.
- [ ] RPM is one of 60/70/80/90/100/110/120.
- [ ] Flow is 3.0-3.5 ml/s.
- [ ] Display temperature is RT (`20`), `40-95°C`, or BP (`98`); **`96` and `97` are never output**; normal coffee recipes stay `86-95°C`.
- [ ] Pause is 0-59 s (adjusted for roast age when roast date is given).
- [ ] Pour count is 3-5 and is the minimum effective count.
- [ ] Avoided risky combination: very fine grind + high temp + multiple vibrations + long dwell.
- [ ] If RO water is used, compensation favors grind/dwell before temperature.
- [ ] Troubleshooting routes each change exactly one variable.

## Common Pitfalls

1. **Treating 54-60 as the only xBloom pour-over range.** It is a stable sweet zone, but high-expression or iced flash-brew coffees may need 44-52 and dark coffees may need 62-68.

2. **Using flow rate as the main dial-in tool.** The xBloom range is only 3.0-3.5 ml/s, so grind, dwell, temperature, and vibration matter more.

3. **Adding 5 pours to look professional.** Use 3 pours by default; 4 for complexity or official-style stability; 5 only with a clear reason.

4. **Over-agitating natural or anaerobic coffees.** It can increase fines migration, astringency, and clogging.

5. **Compensating RO water only by raising temperature.** This can sharpen acidity and increase dryness. Adjust grind/dwell first.

6. **Ignoring ratio changes.** On-device ratio changes may add/subtract water from the final pour. Recalculate all pours instead of casually changing ratio before brew.

7. **Ignoring WAIT.** WAIT is often a physical/setup or slow-drainage issue; fix grind/vibration/setup before changing flavor variables.

8. **Chasing TDS/EY over taste.** Standout Coffee's xBloom case showed a higher extraction point could taste more astringent; the best cup was selected by taste.

9. **Using room-temp/low-temp water or full 240 ml hot water for iced pour-over.** Iced flash-brew needs ~2/3 hot water at `93-95°C` (for light roasts) plus ~1/3 pre-placed ice in the server, and `2-4` steps finer grind.

10. **Fixing every flaw with grind size.** Sour + bitter together is channeling (fix pour pattern / bloom wetting, not grind); watery yet balanced (neither sour nor bitter) is low TDS or wave-filter high-water bypass (tighten brew ratio or split oversized pours, not finer grind).
