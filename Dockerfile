# One container per user. Never shared between users.
FROM python:3.13-slim

RUN apt-get update && apt-get install -y --no-install-recommends nodejs npm ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv==0.13.9

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
ARG WITH_CLAUDE=1
RUN if [ "$WITH_CLAUDE" = "1" ]; then pip install --no-cache-dir '.[claude]'; else pip install --no-cache-dir .; fi

RUN useradd --create-home --uid 10001 cos
USER cos
ENV HOME=/home/cos COS_SECRETS_DIR=/run/secrets
VOLUME ["/data", "/home/cos"]
EXPOSE 8765
CMD ["cos", "--roles", "/config/roles", "--data-dir", "/data", "--settings", "/config/cos.yaml", "serve", "--host", "0.0.0.0", "--port", "8765"]
