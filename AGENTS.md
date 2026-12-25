This is a Blood package (`package.blood` + `.blood` files).
Run `blood guide` for syntax/laws, `blood guide std` for typed stdlib signatures, and `blood guide list` for all topics.
Run `blood check` and `blood test` after edits (both auto-sync disk).
For integration tests, rebuild with `blood build --release -o git-sap`, then run `BLOOD_NO_VERDICT_CACHE=1 blood test` in `tools/`. This separate package also owns the benchmarks. Run `blood check` and `blood lint tools` there after tooling edits.
