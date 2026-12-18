FROM python:3.12-slim
WORKDIR /app
COPY tools/paimon-constraints.txt tools/
COPY services/paimon-guide/requirements-chatgpt.txt services/paimon-guide/requirements-model.txt services/paimon-guide/
COPY services/paimon-mcp/requirements.txt services/paimon-mcp/
COPY services/paimon-agent/requirements.txt services/paimon-agent/
# HTTP and MCP both explicitly load this target under -I -S. No user site or Windows caches.
RUN python -I -m pip install --no-cache-dir --disable-pip-version-check \
    --target /app/.tools/paimon-mcp -c tools/paimon-constraints.txt \
    -r services/paimon-guide/requirements-chatgpt.txt \
    -r services/paimon-agent/requirements.txt -r services/paimon-mcp/requirements.txt \
    && mkdir /state && chown 10001:10001 /state
COPY services/ services/
ENV HOME=/state LOCALAPPDATA=/state PAIMON_PREPARE_DB=/state/preparation.sqlite3
USER 10001:10001
EXPOSE 17654
ENTRYPOINT ["python", "-I", "-S", "-B", "-u", "-X", "utf8", "services/paimon-guide/server.py", "--container", "--agent-trace", "/state/game-agent.jsonl"]
CMD ["--mode", "mock"]
