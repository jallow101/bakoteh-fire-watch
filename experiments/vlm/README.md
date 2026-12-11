# Can a small vision-language model spot dump fires?

First test, 11 December 2026. Model: LFM2.5-VL-450M (Q8_0, vision part F16), **not trained for this task**,
run on a laptop CPU with llama.cpp b13171. Idea from Liquid AI's
[wildfire example](https://docs.liquid.ai/examples/customize-models/wildfire-prevention).

222 Sentinel-2 images of the dumpsite, 2015 to 2026, without dates, circles or painted flames, in random order.
Each was asked three yes/no questions (smoke? active fire? hidden by cloud?).

| Question | Method | Found | False alarms | AUC (0.5 = guessing) |
|---|---|---|---|---|
| Flames | model, close crop | 12 of 12 | 178 of 178 | 0.75 |
| Flames | model, wide crop | 12 of 12 | 178 of 178 | 0.79 |
| Flames | current rule, 2+ pixels | 10 of 12 | 0 of 178 | 1.00 |
| Smoke | model, close crop | 1 of 6 | 1 of 183 | 0.61 |
| Smoke | model, wide crop | 3 of 6 | 16 of 183 | 0.84 |
| Smoke | current flame rule as a stand-in | 5 of 6 | 4 of 183 | 0.91 |
| Hidden by cloud | model, wide crop | 6 of 29 | 30 of 193 | 0.30 |
| Hidden by cloud | Sentinel-2 cloud mask | 28 of 29 | 24 of 193 | 0.94 |

**Result:** untrained, the model is not usable here. It says "fire" for every image.

## Limits
- Labels were made by Claude by eye, before seeing any answers. A person who knows the site should check them.
- Flames were labelled from the same shortwave infrared picture the rule uses, and the rule was tuned on November 2026,
  so the rule's score is flattering. The smoke labels come from the natural colour photo and are the fairer test.
- Only 12 flame and 6 smoke images, several from the same outbreak.
- One wording per question; the JSON style of the original example was tried on 12 images and answered "smoke" for all.

## Repeat it
1. `python experiments/vlm/1_prepare_images.py <folder>` (needs `data/s2_chips/`, made by `pipeline.evidence`)
2. Start `llama-server` with the two model files, then `python experiments/vlm/2_ask_model.py <folder> answers.jsonl <port>`
3. `python experiments/vlm/3_score.py` scores `results.csv`
