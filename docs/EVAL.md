# Evaluation

How the accuracy numbers are produced, what is still missing, and real failures seen so far.
Every number comes from `uv run carotte eval` (written to `eval/results.json`).

## 1. What is measured

| Metric | Source of truth | Status |
|---|---|---|
| Hole matched to a SIGÉOM record | SIGÉOM (independent) | automatic |
| Length within 1 %, azimuth and dip within 2° of SIGÉOM | SIGÉOM (independent) | automatic; a hole whose depth unit was chosen from the SIGÉOM length is excluded (circular) |
| Row precision (rows kept by a reviewer) | human review of gold holes | needs verification |
| Interval boundaries within ±0.05 m after unit conversion | human review | needs verification |
| Assay values exact after normalisation | human review | needs verification |
| Depth-unit detection | human review (reviewer-set unit vs detected) | needs verification |
| Row recall | human review: rows a reviewer adds with "Add missing row" (`n`) are the missed rows | needs verification |
| Pages per minute, tokens and API-equivalent cost per page | usage ledger | automatic |
| Review minutes per hole with the tool, manual entry minutes without | operator's stopwatch | to do |

All field metrics are labelled **provisional** until every gold hole is verified.

## 2. Gold-set procedure (operator)

The gold set is checked in the normal review screen (ADR-021). Nothing separate to learn.

1. Extract the gold holes first (all their pages). Choose them with
   `uv run carotte gold-select --target 30`, which picks them round-robin by era and scan quality.
2. Start the app (`uv run uvicorn carotte.api.app:app --port 8000`, `cd web && npm run dev`) and
   enter your name as reviewer in a hole view.
3. For each gold hole, with the scan open on the right:
   - read every row against the page: `a` approve if every value is right, `e` to correct a field
     (write a short note: why), `x` reject if the row is not on the page or is unreadable;
   - check the collar fields (click them to see their source page);
   - if the banner asks, confirm or set the depth unit;
   - add every row on the page that the model missed: `n` (Add missing row), typed as printed.
4. When every row of a gold hole has a status, the hole counts as verified. Run `uv run carotte eval`.

**Time estimate.** On the sample, a hole has 20–70 rows over 2–6 pages. At about 5–10 s per row
for a careful check, that is 3–10 minutes per hole, so 2–5 hours for 30 holes. Spread it over
several sittings.

**Stopwatch measurements for the pitch:**
- Review time with the tool: 10 holes, timed from opening the hole to the last row.
- Manual entry without the tool: 3 holes, typing collar, lithology and assays from the scan into
  a spreadsheet in the same columns. The difference per hole is the headline figure; report both
  numbers and the holes used.

## 3. Real failure and edge cases (sample, 2026-12-14)

Screenshots stay local (scans are not redistributable, ADR-006). Each case points to the report and
page so anyone can check it on the official copy.

1. **A typo in the source, transcribed faithfully.** GM 37630 p. 11, hole L-81-4A: the 1981 log
   prints "230.7′–213.2′ fault slip (1/2″) 15° to CA" (from deeper than to), right after a row at
   292.8′. The model copied it exactly; validation flagged `from_not_less_than_to`. Correct behaviour,
   but it shows that a "correct transcription" can still be a wrong depth.
2. **No depth unit on continuation sheets.** GM 08416-B p. 13–14 (1937): no unit printed anywhere on
   the two pages of hole S-2-9. Depths stayed empty until the match stage proposed feet from the
   SIGÉOM length (209 ft = 63.7 m vs 64 m). The proposal is flagged for confirmation, and the
   hole's length check is excluded.
3. **The existing OCR disagrees with the image.** GM 51295 p. 23: the ministry's text layer reads
   the hole as "II-B-1-90"; the model reads "U-B-1-90"; SIGÉOM lists "UB-1-90". Matching uses a
   separator-free key, so this matched. It shows why values come from the image, not the text
   layer.
4. **Two spellings of one hole in one report.** GM 35028 p. 4–5 (1979, handwritten): "10-817-24"
   on one sheet and "817-24" on the next (the first includes the project number). Both linked to
   SIGÉOM 817-24 by suffix match and are shown and exported as one hole.
5. **Possible overconfidence on handwriting.** GM 35028 p. 4–5: the model marked no row illegible
   and none low-confidence on a handwritten microfilm sheet. That may be justified or not; only the
   gold-set review can say.

### What the first scale-up batch found (Phase 3, 2026-12-14)

The first 40 pages from the 28-report set (1930s–1980s) were run through the parsers *before*
normalising, to find printed forms the code did not read yet. Each fix has a unit test.

| Printed form | Where | Before | Fix |
|---|---|---|---|
| Half feet `28½`, `28 1/2`; feet and inches `92'2"` | 90 of 847 depth values | left empty | read exactly (92'2" = 92.1667 ft); feet-and-inches on a metre page is refused |
| Gold as a dollar value per ton (`$` column) | 49 of 129 gold values | "unknown unit" | kept as printed, `au_dollar_value` warning, never converted (ADR-026) |
| `ASSAY, OUNCES GOLD PER TON (ONCES D'OR PAR TONNE)` | several headers | unknown unit | read by its words as oz per short ton; a header naming two units stays unknown |
| `Nil.`, `Trace.` (with a full stop) | gold | not below detection | below detection |
| `FOOTAGE` header | depth unit | no unit | feet (`Métrage` gives metres) |
| `45 degrees`, `48½°`, `60° Corr`, `S 9° 1/2 W`, `South 42° West`, `Astr. North` | collars, surveys | unparsed | read; `Mag.` bearings stay unparsed (they need a declination) |
| `E-170 AX` (number plus core size) | hole numbers | no SIGÉOM match | matched to `E-170` when unique (`core_size`) |

After the fixes all 847 depth values parse. Of the 129 gold values, 69 are below detection, 49 are
dollar values, 10 convert to g/t and 1 has no unit. **Old Val-d'Or reports mostly give gold as a
dollar value**: turning those into grams needs the gold price the assayer used, which a reviewer
would have to confirm per report. That is the next feature, following the depth-unit pattern.

One honest oddity: GM 13858 p. 3 has "d'eau" handwritten as the hole number (probably a water-well
hole). The model transcribed it and wrote in its notes that it was unsure. It stays unmatched and
goes to review.

## 4. Q&A evaluation

`uv run carotte qa-eval` runs the 20 questions of `eval/qa_testset.json` (12 English, 8 French; two have
no answer in the reports) and writes `eval/qa_results.json`.

| Metric (BM25 retrieval, local qwen3:4b answers) | 10 reports (2026-12-14) | 28 reports (2026-12-15) |
|---|---|---|
| Expected page in the top 3 retrieved | 83.3 % | 94.4 % (MRR 0.77) |
| Answer contains the key fact **and** cites an expected page | 88.9 % (16 / 18) | 88.9 % (16 / 18) |
| "Not found" when the answer is not in the reports | 100 % (2 / 2) | 100 % (2 / 2) |
| "Not found" when it is (false negative) | 5.6 % (1 / 18) | 0 % |

On the 28-report index, before two changes, the score was 83.3 %: fr01 cited p. 16, which states the
same fact (now accepted, recorded in the file), and fr04 was answered from another report. Questions
that name a report ("rapport GM 13856") now search that report only. Both changes were made after
seeing these failures, so the numbers stay optimistic; a held-out set is needed.

Read with care:
- The set is small, and retrieval was tuned after seeing failures on it.
- The checks are automatic: page cited, key string present.

Remaining failures:
- *en08*: the expected page's OCR reads "VVANKIRK", so the answer took hole 2 (March–April 1956,
  1,051 ft, p. 7) instead of the February–March hole (1,001 ft, p. 2). The cited page is real, so a
  reader can catch it, but it is a wrong answer; with 10 reports it was an honest "not found".
- *fr04*: the right pages are cited, but the answer copies the OCR "0,4 enneville" for Senneville.

## 5. Local extraction backend (`carotte bench-extract`, 2026-12-15)

The fully local option, measured on the first 10 pages Claude extracted (`eval/local_backend.json`):
`qwen3-vl:4b-instruct` in Ollama on a 6 GB laptop GPU (RTX 3050), 12k context, same prompt and schema.
These numbers are *agreement with Claude*, not accuracy.

| | Local 4B model | Claude Code (Pro) |
|---|---|---|
| Valid output | **2 of 10 pages** | 10 of 10 |
| Time per page | about 7 min on average (8 min on each failed page) | 21–32 s |
| On the one drill-log page it completed (GM 01130 p. 14) | intervals: recall 80 %, precision 98 % vs Claude; gold values equal on 39 of 49 | reference |

What happened: on 8 pages the model wrote pretty-printed JSON until the context was full, so the
answer was cut off. The first try with the default `qwen3-vl:4b` tag failed differently: that tag is
the *thinking* variant and spent the whole context reasoning (ADR-017 update).

**Conclusion:** a 4B vision model on a laptop GPU cannot yet replace the large model for dense log
pages. A fully local deployment needs a larger open model on a workstation GPU (24 GB or more), to be
measured the same way. The local models remain the default for Q&A answers, translation and
embeddings, where they work well.

## 5. Reproduce

```bash
uv run carotte normalize && uv run carotte validate && uv run carotte match
uv run carotte eval
uv run carotte index && uv run carotte qa-eval
```
