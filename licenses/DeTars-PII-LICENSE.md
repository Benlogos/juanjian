# DeTars PII composite v3.1 — license and attribution

Base: fastino/gliner2-privacy-filter-PII-multi, Apache-2.0.
Tokenizer derived from microsoft/mdeberta-v3-base; vocabulary/IDs unchanged,
SentencePiece normalization identity, NFC applied to model words only.

Address and multilingual LoRA adapters trained by DeTars on synthetic data.
The multilingual adapter additionally uses Ai4Privacy / Ai Suisse SA's synthetic
pii-masking-openpii-1.5m dataset, revision a785eb528e28be2693c3718a27e066970de5dadb,
CC-BY-4.0, Copyright © 2026 Ai Suisse SA. DeTars modifications: filtering,
category mapping and adjacent full-name/door-address component consolidation.
These adapters do not change the base model license. See the manifest for exact
weight/adapter identities. This file is an attribution note, not a new license.
