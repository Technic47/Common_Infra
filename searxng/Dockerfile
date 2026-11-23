# Shared web search (SearXNG) for all projects (newBikeService bs-ai today, others later) and AI agents on the LAN
# (Hermes). JSON answers for agents, HTML UI for humans on <host>:8082. The secret comes from the environment
# (SEARXNG_SECRET). Settings baked in (no bind mounts), like every other Infa image.
FROM searxng/searxng:2026.11.2-cccbc9e15
COPY settings.yml /etc/searxng/settings.yml
