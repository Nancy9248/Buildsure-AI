# BuildSure AI - production image (Milestone 4)
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    BUILDSURE_DB=/data/buildsure.db \
    BUILDSURE_REPORT_DIR=/data/reports

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
# Windows editors may save the script with CRLF line endings; Linux needs LF.
RUN sed -i 's/\r$//' entrypoint.sh && mkdir -p /data/reports

VOLUME /data
EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8501/_stcore/health', timeout=4).status == 200 else 1)"

ENTRYPOINT ["sh", "entrypoint.sh"]
