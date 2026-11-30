# Hard-coded recommendation weight evaluation

Offline evaluation of the current production retrieval coefficients, not an
end-to-end Jev quality benchmark. No database/model calls, profile edits or
production weight changes were made. Reference data: `eventide-synthetic-v2`.

## Purpose of the labels

Benchmark labels are a provisional answer key: they state which fictional
profile/event pairs should be suitable recommendations. They let us compare orders
using precision, recall and discounted graded relevance, instead of selecting
weights because their output looks different. They are never sent to Jev, used to
fit Jev or written to the user database. They do not affect For You. These particular
labels are synthetic and assistant-reviewed, so they are useful regression checks
but not independent evidence of optimal weights for real users.

## Current production coefficients

| Feature | Low-data mode | Other mode |
| --- | ---: | ---: |
| Tag match | 0.3 | 0.4 |
| Upcoming-date recency | 0.3 | 0.2 |
| Trending | 0.3 | 0.1 |
| Popularity | 0 | 0.1 |
| Budget fit | 0.1 | 0.1 |

At the time of this evaluation, the switch was `count(event_clicked rows for this user) > 10`, meaning
more than ten distinct clicked-event records. It is not total clicks, saves, or
all interactions. Thus a user with many saves but few distinct clicked events
can remain in the low-data mode. This definition deserves review before treating
the two modes as calibrated cold-start versus established-user policies.

Subsequently, at the user's request, the selector was updated to
`SUM(event_clicked.num_clicks) + COUNT(event_saved) > 10`. Repeated clicks and
current saves now count, without changing either coefficient vector or the
logging implementation. The comparisons below remain coefficient comparisons;
they do not establish that ten is an empirically optimal history threshold.

The second vector sums to 0.9. That alone is not a ranking bug: multiplying all
coefficients in one vector by the same positive constant preserves its order.
Normalising it to sum to 1 produced identical orders for all five profiles.

Tag match is a sum of normalised per-tag signals, not a bounded 0–1 event feature.
Its fixture maximum was 2 for four profiles and about 1.683 for Sam. A coefficient
of 0.3 can therefore contribute 0.6 for a two-tag match, whereas 0.3 trending can
contribute at most 0.3. Coefficients are not percentage shares. Assess tag-count
and signal scaling before attributing too much meaning to small coefficient changes.

## Controlled comparison

Actual coefficient dictionaries were read from `retrieve` using Python AST,
without importing the database-backed generator. Seven variants were declared
before viewing outcomes. Each used identical fixture features, personalised
affordability, hard exclusions including calendar membership, and availability
priority before weighted score. Only the listed coefficients changed.

The ordinary benchmark’s `current_weights` strategy is a historical baseline;
its old global-cheap-price feature and different eligibility assumptions were
not used as a proxy for current production. This comparison instead used the
fixture tag/history calculation and shared local affordability, with the current
coefficients and production-style same-day availability tiers.

This still does not execute production SQL, model scoring, recurring/ongoing
handling or final ranking. All fixture profiles have limited history: evaluating
other-mode coefficients on them is a controlled weighting scenario, not validation
of the established-user branch. Tie scores were rounded to 12 decimal places to
avoid reporting insignificant floating-point scale noise as different rankings.

| Variant | Tags | Recency | Trending | Popularity | Budget | Mean P@5 | Mean NDCG@5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| low_current | 0.300 | 0.300 | 0.300 | 0.000 | 0.100 | 56.0% | 86.09% |
| low_shift_trending_to_tags | 0.450 | 0.300 | 0.150 | 0.000 | 0.100 | 56.0% | 86.09% |
| low_shift_recency_to_tags | 0.450 | 0.150 | 0.300 | 0.000 | 0.100 | 56.0% | 86.28% |
| experienced_current | 0.400 | 0.200 | 0.100 | 0.100 | 0.100 | 56.0% | 85.86% |
| experienced_normalized | 0.444 | 0.222 | 0.111 | 0.111 | 0.111 | 56.0% | 85.86% |
| experienced_shift_trending_to_tags | 0.500 | 0.200 | 0.000 | 0.100 | 0.100 | 56.0% | 85.48% |
| experienced_shift_recency_to_tags | 0.500 | 0.100 | 0.100 | 0.100 | 0.100 | 56.0% | 85.86% |

All variants had mean Precision@5 of 56% and Recall@5 of about 72.7% in this
**retrieval-order proxy**. These absolute numbers are not comparable to the
historical three-strategy report, and do not measure live final For You quality.

The largest reference-label improvement was shifting 0.15 from recency to tags
in low-data mode: mean NDCG@5 rose from 86.09% to 86.28% (+0.19 percentage points).
It improved Casey’s cooking-class position but did not improve the mean across
the three tuning profiles; the change was confined to an already-inspected
nominal heldout profile. This is insufficient evidence for deploying new weights.

Increasing tags at the expense of trending in the other mode reduced mean
NDCG@5 from 85.86% to 85.48%. Most variants changed some ordering but did not
change the top-five relevant count. Different order does not imply better relevance.

## Ambiguous-label sensitivity

Five unresolved ratings were varied independently, producing 32 label scenarios:

| Profile / event | Plausible grades used for sensitivity only |
| --- | --- |
| Ari / community run | 0 or 1 |
| Rae / yoga with price and schedule mismatch | 1 or 2 |
| Sam / cooking class with broad Education overlap | 1 or 2 |
| Casey / technology networking with Social overlap | 1 or 2 |
| Noah / games session with unknown logistics | 2 or 3 |

These are uncertainty bounds, not corrected ground truth; the stored labels were
not changed. Combined with seven vectors and five profiles, this gives 1,120
profile/scenario/vector metric comparisons, not 1,120 independent observations.
The low-data recency-to-tag shift did not lower per-profile NDCG in these bounds,
but its benefit remains small and driven by one profile. The other-mode
promote-tags/reduce-trending variant could lower a profile’s NDCG by about 2.02
percentage points in the sensitivity scenarios. No vector is established as an
optimal production setting by this exercise.

## Other fixed policy parameters

- Availability tiers outrank weighted scores. In the fixture, Sam’s relevant Saturday ML event cannot overtake a known-fitting Thursday event merely by changing coefficients. This explains why some relevant counts remain unchanged.
- Retrieval weights choose/order a candidate pool; the live final list is also shaped by Jev judgments, confidence, budget adjustments and exclusions. The fixture has fewer events than production’s default 50-candidate cap, so this cannot establish candidate-recall behaviour at scale.
- The final budget weight is 0.25 on Jev’s 0–4 score scale. Its centred adjustment lies between −0.125 and +0.125, with a maximum pairwise spread of 0.25. It can reorder close scores within applicable match/borderline and schedule tiers; it does not change model eligibility thresholds or the ordering of uncertain fallbacks. This algebraic bound is not empirical calibration.
- The three-day trending half-life and seven-day upcoming-date recency half-life measure different things. No decay tuning was established by this coefficient comparison.
- The confidence floor and supported-borderline band were not tuned. The fictional overall-suitability labels cannot calibrate Jev content confidence without aligned recorded judgments.

## Decision

Keep the current coefficients. The history-mode counting rule has now been
updated as noted above; this is distinct from changing coefficient values.
Then use richer independently rated examples and dense-history profiles for a
controlled follow-up. Shared named configuration can be considered during the
planned final cleanup, without presenting code organisation as ranking improvement.

The JSON calculations are at `/tmp/eventide-weight-evaluation.json`; the offline
runner is `/tmp/eventide-evaluate-weights.py`. No extra backend module, hosted
visualizer, database table, API dependency or paid experiment was introduced.
