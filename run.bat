@echo off
REM BuildSure AI - one-command start for Windows. Double-click or run:  run.bat
if not exist venv (
  echo Creating virtual environment...
  python -m venv venv
)
call venv\Scripts\activate.bat
pip install -r requirements.txt --quiet
if not exist buildsure.db (
  echo First start: creating simulated data...
  python seed_data.py
)
python run_pipeline.py
streamlit run app.py
