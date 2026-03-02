FROM python:3.12-slim

# Install MakeMKV dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    makemkv-bin \
    makemkv-oss \
    eject \
    && rm -rf /var/lib/apt/lists/*

# Note: On most systems you'll need to install MakeMKV manually.
# This Dockerfile assumes the host handles MakeMKV installation
# and the container accesses the drive via device passthrough.

WORKDIR /app
COPY . .
RUN pip install --no-cache-dir .

# Config and data volumes
VOLUME ["/config", "/output"]

ENV MAKEMKV_MCP_CONFIG=/config/config.yaml

EXPOSE 8099

ENTRYPOINT ["makemkv-mcp"]
CMD ["--transport", "streamable_http", "--host", "0.0.0.0", "--port", "8099"]
