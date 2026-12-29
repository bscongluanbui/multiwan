FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.runtime.lock .
RUN python -m pip install --no-cache-dir --require-hashes -r requirements.runtime.lock
COPY app/ app/
COPY agent/ agent/
COPY migrations/ migrations/
RUN mkdir /srv/demo /srv/keys /srv/run && chown 10001:10001 /srv/demo /srv/keys /srv/run
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=25s --start-period=60s --retries=5 CMD ["python","-S","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz',timeout=5)"]
CMD ["uvicorn","app.main:create_app","--factory","--host","0.0.0.0","--port","8080"]


