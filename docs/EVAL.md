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

## 4. Q&A evaluation

`uv run carotte qa-eval` runs the 20 questions of `eval/qa_testset.json` (12 English, 8 French; two have
no answer in the reports) and writes `eval/qa_results.json`.

| Metric (BM25 retrieval, local qwen3:4b answers) | Value |
|---|---|
| Expected page in the top 3 / top 6 retrieved | 83.3 % / 94.4 % (MRR 0.71) |
| Answer contains the key fact **and** cites an expected page | 88.9 % (16 / 18) |
| "Not found" when the answer is not in the reports | 100 % (2 / 2) |
| "Not found" when it is (false negative) | 5.6 % (1 / 18) |

Read with care:
- The set is small.
- Retrieval was tuned after seeing failures on it.
- Two questions were corrected after the first run (the file lists why).
- The checks are automatic: page cited, key string present.

Failures:
- *en08*: the OCR reads "VVANKIRK", "Feb", "Mar", so the honest answer is "not found".
- *fr04*: the answer copies the OCR "0,4 Enneville" for Senneville.

## 5. Reproduce

```bash
uv run carotte normalize && uv run carotte validate && uv run carotte match
uv run carotte eval
uv run carotte index && uv run carotte qa-eval
```
