# Draft for BWS-NG, not sent

For the owner to open, if they want to, at
https://github.com/Selphira/BigWorldSetup-Next-Generation/issues/new?template=rule-or-order-change.yml
The headings are the fields of that form. Read before sending: links and lines were checked on
31 December 2026, BWS-NG at e96985e, Hidden Gameplay Options at v5.3 (199e52d).

**Title:** [Rules] Infinity UI++ and Hidden Gameplay Options: the rule is wider than the mod's own

**Kind of change:** Incompatibility

**Games:** EET, BG2EE, BGEE, SOD, IWDEE

**Mods and components concerned**

`infinity_ui`, `HiddenGameplayOptions` (0, 10-39, 101-103)

**Proposed change**

Remove this rule from `data/rules/incompatibilities.json`:

    infinity_ui(-):HiddenGameplayOptions(0,10,101,102,103,11,...,39)

https://github.com/Selphira/BigWorldSetup-Next-Generation/blob/e96985e/data/rules/incompatibilities.json#L164

What the mod does forbid is already in its record, taken from its tp2, and would stay:
`hiddengameplayoptions(29,30):infinity_ui(0)` and
`hiddengameplayoptions(300,301,302,303,304,306):...|infinity_ui(0)|...`

https://github.com/Selphira/BigWorldSetup-Next-Generation/blob/e96985e/data/mods/HiddenGameplayOptions.json#L726

**Severity:** Error, for the ones that stay

**Source**

- The readme of v5.3: "It is also fully compatible with Pecca's "Dragonspear UI++", "Infinity UI++" and
  IWDEE-UI-BGEE". Its changelog, 4.5: "Added compatibility with Pecca's Infinity UI++".
  https://github.com/Argent77/A7-HiddenGameplayOptions/blob/v5.3/HiddenGameplayOptions/readme/readme.txt#L42-L43
- The tp2 of v5.3: the check against Infinity UI++ is commented out in 25 components, 10 for example,
  and active in 29 and 30.
  https://github.com/Argent77/A7-HiddenGameplayOptions/blob/v5.3/HiddenGameplayOptions/HiddenGameplayOptions.tp2#L449
  https://github.com/Argent77/A7-HiddenGameplayOptions/blob/v5.3/HiddenGameplayOptions/HiddenGameplayOptions.tp2#L685
- An installation test, on a made-up EET folder with WeiDU 251, not in a real game: 22 components
  (10-14, 16-20, 22-25, 27, 32-37, 39) install over Infinity UI++ 1.42 without errors.

If you know of a problem in play that the rule is there for, I would be glad to hear which one.
