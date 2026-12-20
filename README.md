# agent-lock

Produce and check **hash-addressed agent configuration lockfiles**.
The companion [acve registry](https://github.com/hummbl-io/acve) validates
and matches lockfiles.

A lockfile records the resolved config and its `provenance.config_sha256`.
Version 0.1 hashes the UTF-8 bytes of Python's compact, sorted-key JSON
with ASCII escaping and the top-level `provenance` field excluded.
This encoding can differ from RFC 8785 (JCS). Check compatibility before
comparing digests across implementations.

## Install / run

```bash
python -m agent_lock produce config.json -o agent-lock.json
python -m agent_lock verify agent-lock.json
python -m agent_lock hash config.json
python -m agent_lock drift agent-lock.json config.json
```

Install with `pip install .` to use the `agent-lock` console script.

## Reading the results

- `verify` checks that the stored digest matches the configuration. Anyone
  who can change the file can recompute it. Get the baseline from a trusted
  source, such as a reviewed commit. Verify authorship separately.
- `drift` checks the baseline first, then compares configuration fields,
  including policy, permissions, model identity, tool membership and order.
  It ignores top-level provenance. Findings use zero-based tool indexes.
- When a locked tool carries a schema or schema digest, supply the live schema
  inline or use `--registry registry.json` to look up an absent schema by name.
  A matching digest string alone is insufficient. An unresolved or invalid
  schema counts as a finding. Only use trusted registry locations. Local
  paths and `file:`, `https:` and `http:` URLs are supported.
- Exit code `0` means success, `1` means a mismatch or incomplete comparison,
  and `2` indicates an input, registry load, or file error. The CLI and static
  registries require UTF-8 JSON objects with unique keys and finite numbers.

A clean comparison can still contain unresolved pins. Use `pins.pin_issues`
and `pins.tool_issues` to check completeness. The Python `lock` API adds
schema pins for inline tool schemas. The `resolve` API uses a resolver to
look up model pins and tool schemas before locking.

## Status

v0.1 — canonicalization, hashing, produce, verify, `lock` (tool schema
pinning), model-pin validation, registry-backed `resolve` (`FileRegistry`,
`UrlRegistry`, `CompositeResolver`), live hosted sources (`OllamaResolver`,
`OpenRouterResolver`), and `drift` detection.

## Security

Lockfiles contain the configuration. Keep secrets out of inputs and avoid
printing sensitive configs to shared logs. By default `produce` writes the
full document to stdout. Use `-o` in a trusted directory to replace a file
atomically with a new owner-only file on POSIX. Existing permissions are
not preserved. The destination must be a regular file or a new path.
Symlink destinations are refused.

[Report security issues privately](SECURITY.md) using synthetic examples.

## License

MIT.
