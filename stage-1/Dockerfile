FROM python:3.14-slim
WORKDIR /app
COPY --chmod=0444 service.py /app/service.py
ENV PORT=8080 STATE_PATH=/data/exposure.sqlite3 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN mkdir /data && chown 10001:10001 /data
USER 10001:10001
VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=5s --timeout=2s --start-period=5s --retries=3 CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8080')+'/health', timeout=1)"
CMD ["python", "/app/service.py"]
