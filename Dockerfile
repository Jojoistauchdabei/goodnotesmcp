FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml ./
COPY server.py ./
COPY goodnotes ./goodnotes

RUN pip install --no-cache-dir .

ENV MCP_TRANSPORT=streamable-http \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8000 \
    MCP_STATELESS=1 \
    GOODNOTES_OUTPUT_DIR=/data \
    GOODNOTES_DIR=/data

VOLUME ["/data"]
EXPOSE 8000

CMD ["python", "server.py"]
