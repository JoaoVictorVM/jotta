# The image `jotta eval run` builds to run an agent on a case. Its build context holds only the Jotta package:
# never the evals, their reference solutions or the Git history of the repository.
FROM node:22-bookworm-slim

ARG CLAUDE_CODE_VERSION=latest
ARG CODEX_VERSION=latest

RUN apt-get update \
    && apt-get install -y --no-install-recommends git python3 python3-pip python3-venv ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN npm install --global "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" "@openai/codex@${CODEX_VERSION}" \
    && npm cache clean --force

COPY jotta /opt/jotta
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir /opt/jotta "pytest>=8.0" \
    && ln -s /opt/venv/bin/python /usr/local/bin/python \
    && rm -rf /opt/jotta

# The workspace is a bind mount that may belong to another user, and the agent commits only when a case asks it to.
RUN git config --system --add safe.directory '*' \
    && git config --system user.name "Jotta Eval" \
    && git config --system user.email "eval@jotta.invalid" \
    && git config --system init.defaultBranch main

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    DISABLE_AUTOUPDATER=1

USER node
WORKDIR /work
