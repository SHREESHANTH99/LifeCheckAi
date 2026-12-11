# Workspace Agent Rules
- NEVER read or grep: package-lock.json, Cargo.lock, *.csv, *.pkl, *.joblib, screenshots/, docs/images/, .next/, node_modules/, venv/.
- Only read files explicitly listed in the prompt or directly imported by them.
- Keep responses under 150 words: list edited files + verification command output only. No prose explanations.
- Do not refactor untouched files. Do not add comments stating what code does.
- Always run the exact verification command at the end of the prompt before finishing.