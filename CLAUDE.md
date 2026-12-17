# Project Goal

The end goal is a personal iphone app with the following features:

- Scrapes the Arxiv daily
- Allows the user to save papers of interest
- Uses game features (e.g. streaks) to encourage daiy use
- Orders list of papers based on a neural network that learns user preferences over time via reinforecement (likes, paper clicks, paper saves)

## Project structure

- The backend should be written in Python in the `backends` folder
- The backend runs in the miniconda ``pulsar_ph`` enviornment

## Guardrails

- Do not ever alter user-made coding enviornments. Any testing with package issues should be done in scratch enviornments.
