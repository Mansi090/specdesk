# What is wrong with the source data

The corpus is 15 scanned Indian Standards (260 pages, 28 MB) from Public.Resource.Org's
collection on archive.org. Every file already has a text layer made by someone else's OCR. That
layer is usually readable, and sometimes confidently wrong. Pages below are 1-based PDF positions.
"Page shows" was read from a rendered image of the page.

## Failures seen with PyMuPDF `get_text()`

| # | File, page | What came out | What the page shows | Why it matters |
|---|---|---|---|---|
| 1 | is.2708.1993.pdf, p7, Table 2 | Grade 2 yield stress `310` | `370` MPa | Plausible wrong number. Nothing downstream can detect it. |
| 2 | is.4896.1992.pdf, p7, Table 2 | Grade 3 hardness `310, Adin` | `340, Min` | Same. |
| 3 | is.210.2009.pdf, p8, Table 3 | FG 350 hardness `107 to 24 1`; FG 150 `IJO to 180` | `207 to 241`; `130 to 180` | A requirement changes by 100 HBW. |
| 4 | is.210.2009.pdf, p7, clause 13 | Test bar tolerance `+5mm` | `+2 / -0 mm` | A stacked tolerance collapsed into a different number. |
| 5 | is.2644.1994.pdf, p7, Table 2 | CS 1230 yield stress `I 001;`, placed away from its row | `1 000` MPa (last digit smudged in the scan) | The value cannot be found by searching for it. |
| 6 | is.7754.1975.pdf, p6, clause 3.2 | `not be less than 100 nuns` | `100 mm²` | The unit is lost. |
| 7 | is.8800.1997.pdf, p8, clause 6.1.3 | Test block thickness `30 23 mm` | `30 ±3 mm` | The ± sign became a digit. |
| 8 | is.5519.1979.pdf, p13, Table 5 | Only the radii, garbled: `15 20 30 50 70 90 !2U` | Nine wall-thickness columns, each with a radius | The column headings are missing, so no radius can be matched to a wall thickness. |
| 9 | is.210.2009.pdf, p6 | `4 GRADES There shall be seven grades of grey iron castings General requirements relating to the supply...` | Two columns; clause 4 continues at the top of the second column | Clauses 3 and 4 are spliced, and clause 9 comes out before clause 7.1. This breaks clause-based chunking. |
| 10 | is.9630.1980.pdf, p23 | Nothing | Fig. 8, a labelled drawing of the pressure chamber technique | No text layer at all on this page. |

Patterns that repeat across files:

- Many files put nearly every word on its own line, so line breaks carry no meaning.
- `1` and `/` are confused inside grade names: IS 1865 has `SG 400/l 5` and `350122` for
  `SG 400/15` and `350/22`. Exact keyword search on a grade can miss its own table.
- Decimal points are read as `’`, `-` or `,`. IS 1500 and IS 1608 really do print a decimal comma.
- The carbon equivalent formula is destroyed wherever it appears (for example
  `C + +? + %_.!.!ti + Ni ;5””` in is.4896.1992.pdf, p8).
- Page 1 is a cover sheet added by the uploader, not part of the standard. Pages 2 and 3 are
  empty or an image reading "BLANK PAGE". They have no text layer, so an OCR fallback will run on
  them for nothing.
- The same clauses are repeated almost word for word in six steel casting standards, so near
  duplicates compete for the top ranks.

## What `needs_ocr` means in the manifest

`true` means at least one page with real content has no usable text layer: IS 9630 (cover p4 and
Fig. 8 on p23) and IS 7754 (cover p4, printer's line on p14). The filler pages 2 and 3 are not
counted. `false` does not mean the text is correct: failures 1 to 5 and 7 to 9 are in files marked
`false`. A fallback that runs only on empty pages will not repair them.

## How the golden set handles this

- Expected answers follow the printed page, not the text layer. `table-01`, `table-07`,
  `table-09`, `multi-05` and `fact-20` depend on a value the text layer gets wrong. A system can
  retrieve the right page for these and still answer wrongly.
- For `fact`, `table` and `typo` rows, `sources` lists alternatives: each page answers the question
  alone. For `multi` rows, every listed page is needed. Recall@10 as a share of listed pages is
  therefore strict on questions with several alternatives (`fact-09` has six), so report hit rate
  next to it.
- The questions and answers were drafted by an AI and checked against page images by the same AI.
  They need a review by a person.
