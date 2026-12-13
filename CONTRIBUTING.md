# Contributing

Use Python 3.10+ on Linux or macOS. Run the development commands in the README.
`uv.lock` pins development dependencies; the installed package has none.

Prefer an integration flow through actual CLI, persistence, HTTP, and SDK
boundaries. Keep fixture truth separate from the roleplayer's inputs. Do not
mock the relay or provider to establish that a workflow works. A regression
should name the observed failing boundary and assert its externally visible
outcome. Keep tests focused on user behavior rather than private call order.

Include documentation for changes to the public Python API, CLI, protocol, or
provider compatibility. Preserve explicit completion and cancellation; an idle
period is not evidence that an application finished. Never overwrite a reply or
reuse a session directory for a new run.

Use synthetic fixtures. Do not commit prompts, transcripts, credentials, customer
data, or artifacts copied from a private deployment. Contributions are under MIT.
