# Groq Rotator for OpenCode / Termux

- Python standard library only.
- Listens only on 127.0.0.1:28572.
- Does not send separate quota-check requests.
- Detects upstream 429 responses from real OpenCode requests.
- Reads keys from ~/.config/groq-rotator/keys.json.
- Persists cooldown state in state.json.
- Health endpoint: http://127.0.0.1:28572/health

IMPORTANT:
This is an initial implementation for local validation. It has not yet been connected to OpenCode.
Do not put real API keys in chat. Keep keys.json private (chmod 600).
A 429 can mean a temporary RPM/TPM limit or a daily limit; cooldown is derived from Groq response headers where available.
Groq quotas are organization-level, so separate keys in the same organization do not create separate quotas.
