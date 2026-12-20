FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp YAMIR_CONTAINER_DEMO=1
COPY LICENSE NOTICE DISCLAIMER.md ./
COPY packages/yamir-core/LICENSE ./packages/yamir-core/
COPY packages/yamir-core/yamir_core/*.py ./packages/yamir-core/yamir_core/
COPY memory_plane/*.py memory_plane/yamir_radar_curated_*.json ./memory_plane/
COPY memory_plane/yamir_public_library/03_evidence/findings/*.md ./memory_plane/yamir_public_library/03_evidence/findings/
COPY memory_plane/yamir_public_library/05_measurement/*.md ./memory_plane/yamir_public_library/05_measurement/
COPY scripts/__init__.py scripts/yamir_hub_server.py ./scripts/
COPY web/yamir_hub/*.js web/yamir_hub/*.css web/yamir_hub/*.png web/yamir_hub/index.html web/yamir_hub/icon.svg web/yamir_hub/manifest.webmanifest ./web/yamir_hub/
COPY yamir/__init__.py yamir/__main__.py ./yamir/
USER 65532:65532
EXPOSE 18792
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:18792/api/v1/health',timeout=2).close()"]
ENTRYPOINT ["python", "-B", "-m", "yamir", "serve", "--demo", "--port", "18792"]
CMD ["--lang", "en"]
