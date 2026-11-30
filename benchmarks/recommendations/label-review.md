# Synthetic benchmark label review

Assistant consistency review of all 100 profile/event pairs. This is a review of
author-created synthetic examples, not independent human ground truth. No live
accounts, database requests, paid model calls or production weights were changed.

## Clear correction

`art-weekend` / event 9 (Historic neighbourhood walk) changed **2 → 0** because
it is already on the calendar. The same rule already gave `tech-evenings` / event
15 grade 0. Past/out-of-window, rejected and calendar events are hard exclusions;
the validator now rejects any positive grade, including grade 1, for these cases.

Dataset version: `eventide-synthetic-v1` → `eventide-synthetic-v2`. The other 99
grades, profile/event data, historical weights and ranking formulas were retained.

## What these labels mean

Grades measure overall recommendation suitability, not Jev content fit alone:

- **0:** poor match or hard-excluded.
- **1:** weak/indirect exploration; not reference-positive for precision/recall.
- **2:** relevant with partial topical evidence, uncertainty or a soft constraint mismatch.
- **3:** strong topical relevance and suitable known constraints.

Budget and schedule are soft preferences. A mismatch can reduce suitability without
making the event irrelevant. Unknown price/time is uncertainty, not a proven conflict.
No budget ceiling does not imply a preference for cheap events. Saved history does
not mean calendar membership; a previously saved event can remain eligible.

## Complete reviewed grade matrix

Ari = Art/Photography, Saturday daytime, $25; Rae = Fitness/Outdoors, weekend
mornings, free; Sam = Technology/Education, Wednesday/Thursday evenings, $30;
Casey = Food/Social, no schedule preference, $80; Noah = Games/Music, no budget or
schedule preference. The fixture uses its fixed December 1, 2026 snapshot.

| Event | Ari | Rae | Sam | Casey | Noah |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1. Gallery photography walk | 3 | 2 | 0 | 0 | 0 |
| 2. Clay and colour workshop | 0 | 0 | 0 | 0 | 0 |
| 3. Saturday community run | 1 | 3 | 0 | 0 | 0 |
| 4. Python beginners meetup | 0 | 0 | 3 | 1 | 0 |
| 5. Local tasting evening | 0 | 0 | 1 | 3 | 1 |
| 6. Cooperative board games | 1 | 0 | 1 | 0 | 3 |
| 7. Sunday acoustic session | 1 | 0 | 0 | 1 | 3 |
| 8. After-work yoga | 0 | 2 | 0 | 0 | 0 |
| 9. Historic neighbourhood walk | 0 | 2 | 0 | 0 | 0 |
| 10. Intro to machine learning | 0 | 0 | 2 | 1 | 0 |
| 11. Community cooking class | 0 | 0 | 1 | 3 | 0 |
| 12. Beginner photography online | 2 | 0 | 0 | 0 | 0 |
| 13. Early morning hike | 1 | 3 | 0 | 0 | 0 |
| 14. Arena music performance | 0 | 0 | 0 | 1 | 3 |
| 15. Technology networking breakfast | 0 | 0 | 0 | 2 | 0 |
| 16. Independent art exhibition | 2 | 0 | 0 | 0 | 0 |
| 17. Previously finished workshop | 0 | 0 | 0 | 0 | 0 |
| 18. Long description film discussion | 1 | 0 | 1 | 2 | 1 |
| 19. Volunteer garden day | 1 | 0 | 0 | 1 | 0 |
| 20. Pop-up games session | 0 | 0 | 0 | 0 | 2 |

## Review findings and unresolved judgments

**Positive controls retained:** Ari’s photography walk; Rae’s community run and
morning hike; Sam’s Python meetup; Casey’s tasting/cooking events; Noah’s games
and music events. They have concrete stated-topic evidence. Noah’s $150 music
performance remains grade 3 because that profile has no budget preference.

**Uncertain/constraint-mismatch positives retained:**

| Pair | Retained grade | Reason / decision still needed |
| --- | ---: | --- |
| Ari / 12 Photography online | 2 | Explicit Art/Photography and saved history, but Wednesday conflicts with the stated Saturday schedule. |
| Ari / 16 Art exhibition | 2 | Direct Art interest on Saturday, but time/duration are unknown. |
| Rae / 1 Photography walk | 2 | Outdoors and weekend-morning fit; photography focus is only a partial match to the fitness preference. |
| Rae / 8 Yoga | 2 | Fitness match, but both price and schedule conflict. Human review should decide whether 1 or 2 is appropriate. |
| Rae / 9 Historic walk | 2 | Outdoors, free and Sunday morning; history focus is weaker than a fitness event. |
| Sam / 10 Machine learning | 2 | Strong Technology/Education connection and within budget; Saturday conflicts with the weekday-evening schedule. |
| Casey / 15 Tech networking | 2 | Social overlap and within budget, but technology focus is not explicitly selected. |
| Casey / 18 Film discussion | 2 | Social overlap and within budget, with an unselected Film/Culture focus. |
| Noah / 20 Pop-up games | 2 | Games match; time, duration, price and venue are uncertain. Grade 2 is a suitability judgment, not low content relevance. |

**All 17 grade-1 labels remain provisional:** none were automatically lowered to
zero or raised to relevance merely to improve scores. Many have no explicit topic
connection; they need a human judgment about acceptable exploration.

| Profile | Event IDs needing review |
| --- | --- |
| Ari | 3, 6, 7, 13, 18, 19 |
| Sam | 5, 6, 11, 18 |
| Casey | 4, 7, 10, 14, 19 |
| Noah | 5, 18 |

In particular, Sam’s cooking class (11) has the broad Education tag. Grade 1
assumes that Education does not mean interest in every subject; grade 2 could also
be defensible without a more specific profile. Richer profile/event evidence or
independent human ratings are needed. Generic one-line descriptions cannot resolve
every semantic disagreement.

Before the review, 90 of the 100 rationales were generic boilerplate. This review
explains key cases but does not pretend those generic rationales substantiate each
subjective grade. The remaining 55 grade-0 content judgments are also provisional;
only the ten hard-exclusion zeros are mechanically determined.

## Metric ceilings and comparison

Grades 2–3 count as reference-positive. With fewer than five positives, even a
perfect top-five list cannot achieve 100% precision under the documented fixed-K
metric. Missing positions still count as misses.

| Profile | Eligible reference positives | Maximum Precision@5 |
| --- | ---: | ---: |
| art-weekend | 3 | 60% |
| outdoor-mornings | 5 | 100% |
| tech-evenings | 2 | 40% |
| food-social | 4 | 80% |
| new-user | 4 | 80% |

All 15 before/after strategy rankings were identical. Ari’s Recall@5 changed from
75% to 100%, and NDCG@5 from about 89.3% to 96.2%, solely because the unreachable
calendar positive was corrected. Precision@5 stayed at 60%. All other profiles’
metrics were unchanged. This is an evaluator correction, not evidence of better
recommendations. The current report has 65 zeroes, 17 ones, nine twos and nine threes.

## Limits before weight tuning

- Have teammates rate difficult pairs independently, record disagreements and resolve them before freezing another benchmark version. Do not tune labels after seeing a favoured strategy win.
- Calendar, rejection and date exclusions can be checked deterministically; topic and soft-constraint grades need human adjudication.
- This fixture cannot validate age-aware scoring: profiles have no age field. "New user" means no interaction history, not missing onboarding interests.
- Tags such as Technology, Photography and Education are fixture vocabulary, not proof of the current live taxonomy or inventory coverage.
- The offline scorer uses historical approximations, not production SQL, recurring/ongoing handling or the full availability/Jev pipeline.
- All five profiles have now been inspected. The tune/heldout split remains a designation; use fresh unseen examples for a final generalisation claim.
- Event 18 is named "Long description film discussion" but its fixture description is short. It does not test long-text handling.

Before/after reports for this review: `/tmp/eventide-benchmark-labels-before.json`
and `/tmp/eventide-benchmark-labels-after.json`. The original v1 input was preserved
locally at `/tmp/eventide-benchmark-labels-v1-dataset.json`. No paid calls were made.
