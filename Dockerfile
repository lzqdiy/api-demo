FROM node:24-slim AS frontend
WORKDIR /ui
COPY front-demo/package*.json ./
RUN npm ci --no-audit --no-fund
COPY front-demo/index.html front-demo/vite.config.js ./
COPY front-demo/src ./src
RUN npm run build

FROM python:3.12-slim AS base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
ARG OFFLINE=0
RUN --mount=type=bind,target=/src \
    if [ "$OFFLINE" = 1 ]; then export PIP_NO_INDEX=1 PIP_FIND_LINKS=/src/.wheels; fi && \
    python -m pip install --no-cache-dir -r requirements.txt

FROM base AS test
RUN --mount=type=bind,target=/src \
    if [ "$OFFLINE" = 1 ]; then export PIP_NO_INDEX=1 PIP_FIND_LINKS=/src/.wheels; fi && \
    python -m pip install --no-cache-dir pytest==9.2.0 httpx==0.29.0
COPY main.py auth.py test_auth.py test_main.py ./
RUN python -m pytest -q

FROM base AS runtime
COPY --from=test /app/main.py /app/auth.py ./
COPY --from=frontend /ui/dist ./front-demo/dist
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
