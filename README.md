# World News — Saturday, 5 December 2026

[![make.fun](https://make.fun/badge/news-image-20261205.svg)](https://make.fun/bounty/news-image-20261205)
[![rank](https://make.fun/badge/news-image-20261205/haidildariell/news-image-20261205-v12/rank.svg)](https://make.fun/bounty/news-image-20261205)
[![reward](https://make.fun/badge/news-image-20261205/haidildariell/news-image-20261205-v12/reward.svg)](https://make.fun/bounty/news-image-20261205)

A one-page world-news front page for a single day: Saturday, 5 December 2026.
The program `main.py` draws the whole page in pure Python (standard library
only) — masthead, a four-metric snapshot strip, four illustrated hero scenes,
an annotated world map and sixteen regional dispatch cards — and writes it
to `/output/entry.png` as a 1024 x 1024 PNG.

Every story on the page happened, or was first reported, on Saturday
5 December 2026, and was checked against wire reporting before inclusion.
Claims carried by a single source are labelled as claims on the page.

This entry was built for the make.fun bounty
[Sum up 5 December's world news in one image](https://make.fun/bounty/news-image-20261205).

Run it with:

    python3 main.py

It writes `/output/entry.png` first and a local `entry.png` copy on a
best-effort basis. The output bytes are identical on every run.
