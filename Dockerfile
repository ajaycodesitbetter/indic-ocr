FROM python:3.12-slim-bullseye

# Tesseract with the Hindi and English language data is the only system dependency.
# Bullseye carries Tesseract 4.1.1, the version every number in the README was measured with;
# the current slim tag is bookworm, which carries 5.x and has never been tested with this pipeline.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-hin \
 && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY indic_ocr ./indic_ocr
RUN pip install '.[serve]'

RUN useradd --create-home --shell /usr/sbin/nologin ocr
USER ocr

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"

CMD ["indic-ocr", "serve", "--host", "0.0.0.0", "--port", "8000"]
