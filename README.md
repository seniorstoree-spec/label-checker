# Label Checker

Compare a product label photo against a spec sheet in any language and script. Review aid only.

Production deploys from `main`; the build tag in the app header shows which build is live.

The Vercel Git connection was re-established on 2026-12-08; this line exists to prove a push deploys.

Product library: saved products with a reference spec and reference labels, stored in a private Vercel Blob store (storage.py).
Second push check 2026-12-08.

Multilingual: langkit.py folds every script the same way (digits, optional marks, Arabic letter shapes, no-space scripts). The reader prompts ask for the script printed and never a translation.


