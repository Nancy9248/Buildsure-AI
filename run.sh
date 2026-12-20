#!/bin/sh
# BuildSure AI - one-command start for Mac/Linux:  sh run.sh
[ -d venv ] || python3 -m venv venv
. venv/bin/activate
pip install -r requirements.txt --quiet
[ -f buildsure.db ] || { echo "First start: creating simulated data..."; python seed_data.py; }
python run_pipeline.py
streamlit run app.py
