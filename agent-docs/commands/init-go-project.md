# init-go-project

Initialize a new Go project with mise tooling and best practices.

## Usage:
`/init-go-project [project-name]`

## Process:
1. Pin Go, golangci-lint and task with `mise use --pin go@latest golangci-lint task`, which writes exact versions to `mise.toml`
2. Initialize the Go module, taking the module path from the repository's git remote (ask if there is none)
3. Create basic project structure
4. Set up golangci-lint configuration
5. Create basic Taskfile.yml for common tasks

## Examples:
- `/init-go-project my-cli-tool`
- `/init-go-project auth-service`

## Output:
- `mise.toml` pinning the Go version
- Go module initialized
- Basic project structure created
- Development tools installed and configured

## Notes:
- Uses mise for Go version management
- Takes the module path from the git remote
- Includes golangci-lint and task by default
- Creates standard Go project layout
