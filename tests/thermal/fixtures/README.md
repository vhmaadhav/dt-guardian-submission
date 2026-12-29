# Test fixtures for the thermal model

## `iec_annex_c.csv`

Worked example from **IS 2026 (Part 7):2009**, Annex C (Tables C.1 and C.2), which is the BIS adoption of
**IEC 60076-7:2005**, Annex C. Open copy: <https://law.resource.org/pub/in/bis/S05/is.2026.7.2009.pdf>.

- Steps 0 to 40, at 3-min intervals (`t_min`).
- `ambient_c` and `load_factor` are Table C.1 (input). The time of day column is omitted.
- `hot_spot_ref_c` and `lol_ref_min` are Table C.2 (output). `lol_ref_min` is the loss of life column in
  minutes, as printed, so it is rounded to whole minutes.
- Values were transcribed from a text extraction of the PDF, with OCR noise corrected (for example `29,S` is
  read as 29,5) and decimal commas written as decimal points. The printed tables were not re-checked
  against page images. The test is the cross-check: the model reproduces every hot-spot value to 0.05 K, half the
  0.1 K rounding of the table. A transcription error in the inputs would not allow that.

These values are transcribed for testing only. They are not field data, and they are not a substitute for
the standard. Use the standard itself for any normative question. Test: `tests/thermal/test_iec_annex_c.py`.
