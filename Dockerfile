# Autonomous Document Processing Agent
# Docker deployment

FROM python:3.11-slim

# Set working directory
WORKDIR /app

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for better caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY *.py ./
COPY README.md QUICKSTART.md ./

# Create directories
RUN mkdir -p watched agent_vault

# Create non-root user
RUN useradd --create-home --shell /bin/bash agent \
    && chown -R agent:agent /app
USER agent

# Default configuration
ENV VAULT_PATH=/app/agent_vault \
    WATCHED_DIR=/app/watched \
    POLL_INTERVAL=5.0 \
    APPROVAL_REQUIRED=false

# Volumes for persistence
VOLUME ["/app/watched", "/app/agent_vault"]

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python cli.py status || exit 1

# Default command
ENTRYPOINT ["python", "cli.py"]
CMD ["start", "--no-approval"]

# Usage:
# docker build -t autonomous-agent .
# docker run -d --name agent \
#   -v $(pwd)/watched:/app/watched \
#   -v $(pwd)/vault:/app/agent_vault \
#   autonomous-agent
#
# Process a single file:
# docker run --rm -v $(pwd)/file.txt:/app/file.txt autonomous-agent process /app/file.txt
#
# Run demo:
# docker run --rm autonomous-agent demo --show-output
