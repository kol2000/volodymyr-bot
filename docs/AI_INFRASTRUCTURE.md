# Bubus AI Infrastructure

Last updated: 2026-12-09

## Architecture

| Component | Primary | Secondary |
|---|---|---|
| Proxmox VM | 100 | 101 |
| Hostname | ai-server | ai-analytics |
| LAN address | 192.168.1.186 | 192.168.1.59 |
| Host NUMA node | 0 | 1 |
| vCPU | 16 | 16 |
| RAM | 96 GiB | 48 GiB |
| Ollama port | 11434 | 11434 |
| Context | 12288 | 12288 |
| Inference threads | 16 | 14 |

Primary model:
qwen3:30b-a3b-instruct-2507-q4_K_M

Secondary model:
qwen3.6:35b-a3b-q4_K_M

Vision model:
gemma3:4b

## Routing

Primary:
- Regular dialogue
- Thoughtful responses

Secondary:
- Fact checking
- Article analysis
- Large conversation summaries
- Goal caption analysis
- Editorial tasks

Primary is the fallback for supported secondary tasks.

## Feature flags

BUBUS_AI_ROUTE_FACTCHECK=1
BUBUS_AI_ROUTE_ARTICLE=1
BUBUS_AI_ROUTE_SUMMARY=1
BUBUS_AI_ROUTE_GOAL_CAPTION=1
BUBUS_AI_ROUTE_EDITORIAL=1
BUBUS_AI_PARALLEL_QUEUES=1
BUBUS_WEB_SEARCH_SEARXNG=1
BUBUS_AI_TELEMETRY=1

Verify effective service settings before deployment.
Editorial routing is configured separately for its worker.

## Web search

SearXNG:
http://192.168.1.59:8081/search

Search engines:
- DuckDuckGo
- Yahoo

Fact checking reads actual source pages.
Search snippets alone are not sufficient evidence.

## Analytics

Dashboard:
http://192.168.1.59:8080/

Operational statistics:
http://192.168.1.59:8080/#operations

Backend:
FastAPI, PostgreSQL, Redis.

Deployment directory:
 /home/aiadmin/ai-analytics

Telemetry export:
 scripts/export_inference_telemetry.py

Bubus telemetry database:
 state/inference.sqlite3

Telemetry is imported through restricted SSH access.
Synchronization interval: approximately five minutes.

## Soccer365 TLS workaround

Soccer365 omitted the required intermediate certificate
after its certificate renewal on 2026-12-08.

Intermediate:
GlobalSign GCC R46 AlphaSSL CA 2025

Certificate download:
https://secure.globalsign.com/cacert/gsgccr46alphasslca2025.crt

Local certificate path:
 /etc/bubus/certs/soccer365-intermediate.pem

Verify the intermediate against the system CA store
before installation.

TLS certificate validation and hostname verification
must remain enabled.

Do not enable partial-chain trust.

Remove the workaround after the upstream certificate
chain is confirmed to work without it.

## Goal video recovery

- Recovery window: seven days.
- Retained final results must match published cards.
- Goal timelines must be complete and consistent.
- Ambiguous timelines and clips must be rejected.
- Existing Telegram posts are edited.
- No duplicate posts or uncertain-upload retries.

## Validation

Confirmed in production:
- Both AI models respond.
- Explicit web search uses the secondary model.
- Telemetry is imported successfully.
- Soccer365 HTTPS access is restored.
- Bundesliga shadow batch completed successfully.
- Goal recovery worker executes.

Still pending:
- Complete regression suite result.
- Search answer quality review.
- Confirmed successful recovered video publication.
- Telemetry retention policy.
- Infrastructure backup and restore validation.

This document is an architecture reference,
not a complete automated installation procedure.
