# Security

## Credentials

Use a dedicated OAuth 2 service account with only the scopes and portal permissions required for its work. Keep `INKNOWLEDGE_CLIENT_SECRET` only in the local `.env` file or an operating-system secret store. Never commit `.env`, access tokens, portal cookies, private keys, or exported browser profiles.

The Docker installer mounts `uploads` and `templates` read-only. Portal writes require `INKNOWLEDGE_ALLOW_WRITE=true`; destructive operations additionally require `INKNOWLEDGE_ALLOW_DELETE=true` and MCP-host approval.

## Reporting a vulnerability

Do not publish secrets or exploit details in a public issue. Contact the repository owner privately through their GitHub profile and include the affected version, reproduction steps, and expected impact.
