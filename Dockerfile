FROM python:3.12-slim

# No .pyc files, and logs go straight to the container log instead of sitting
# in a buffer.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Created before the code is copied, so the app files stay owned by root and
# the running process cannot rewrite its own source.
RUN useradd --system --no-create-home --uid 10001 appuser

WORKDIR /srv/app

# Dependencies are copied and installed on their own, so editing the app does
# not invalidate the cached pip layer.
COPY app/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ .

USER appuser

EXPOSE 8000

# Uses Python rather than curl, which is not in the slim image. urlopen raises
# on a 503, so an unhealthy app exits non-zero.
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"

# Two workers suits a free-tier box with 2 vCPUs. Logs go to stdout/stderr so
# Docker collects them.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", \
     "--access-logfile", "-", "--error-logfile", "-", "app:app"]
