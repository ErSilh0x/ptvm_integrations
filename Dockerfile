FROM python:3.14.6-alpine3.23

ENV TZ=Europe/Moscow
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

RUN apk add --no-cache tzdata \
    ca-certificates\
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime \
    && echo $TZ > /etc/timezone

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# Ship only the application source into the image (least surface, no secrets).
# These are the only modules the scripts import (config, ptvm, notifier,
# log_file) plus the four entrypoints. Everything else stays out of the image;
# runtime data dirs and .env are bind-mounted instead.
COPY run_all.py \
     clean_duplicates.py \
     clean_assets.py \
     export_failed_auth.py \
     config.py \
     ptvm.py \
     notifier.py \
     log_file.py \
     /app/

# Run as a non-root user (least privilege). The app writes into /app/out_csv itself export_assets.csv
# /app/logs and /app/reports, so pre-create those dirs and
# give the unprivileged user ownership of /app. If you bind-mount these dirs at
# runtime, make sure the host paths are writable by UID 1000 (user "app").
RUN addgroup -S app && adduser -S -G app -u 1000 app \
    && mkdir -p /app/logs /app/reports /app/out_csv \
    && chown -R app:app /app
USER app

# docker run <image>            -> runs the orchestrator (run_all.py)
# docker run <image> clean_assets.py -> runs a single module
ENTRYPOINT ["python3"]
CMD ["run_all.py"]