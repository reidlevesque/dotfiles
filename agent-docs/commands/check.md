# Check

Run the project's checks and fix what they report.

Find the project's own entry points first, in this order: a `Taskfile.yml` or
`Makefile` check target, Bake targets, the CI configuration, then package
scripts. Run those.

If the project defines none, use the standard tools for each language present:

- Go: `gofmt -l`, `go vet ./...`, `golangci-lint run`
- Rust: `cargo fmt --check`, `cargo clippy --all-targets`
- Shell: `shellcheck`
- Nix: `nix flake check`

Fix only what the checks report, formatting fixes included. Don't commit or
change version numbers during this process. Re-run the failing check after
each fix until everything passes.
