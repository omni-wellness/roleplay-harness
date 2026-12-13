# Security

This is a local development and evaluation tool. It is not an isolation boundary.
The HTTP provider listens only on loopback and has no authentication. Do not
expose it through a public tunnel or use it as a multi-user service. Other local
processes can submit requests; the filesystem owner controls replies and records.

Session directories are created with mode 0700 and records with mode 0600. Files
contain full prompts, context, tool definitions, and replies. They are not encrypted
or automatically redacted. Actor names are labels, not authenticated identities.
Use synthetic data and do not publish raw run artifacts without review.

The relay accepts tool selections; only the application may execute them. Keep
the application's normal argument validation, permissions, sandbox, approvals,
and cleanup. Text returned by a tool is untrusted task input.

For a vulnerability, use the repository's private GitHub vulnerability reporting
feature if enabled. Otherwise open an issue requesting a private reporting channel
without including exploit details or sensitive records.
