#!/bin/sh
# First start: create the simulated data and run the pipeline once.
# Later starts keep the data in the /data volume.
set -e
mkdir -p "$(dirname "$BUILDSURE_DB")" "$BUILDSURE_REPORT_DIR"
if [ ! -f "$BUILDSURE_DB" ]; then
  echo "First start: creating simulated data..."
  python seed_data.py
  python run_pipeline.py || true
fi
exec streamlit run app.py --server.port=8501 --server.address=0.0.0.0 --server.headless=true \
     --browser.gatherUsageStats=false
