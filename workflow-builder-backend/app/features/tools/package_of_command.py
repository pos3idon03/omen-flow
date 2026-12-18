"""Which package a uvx or npx command line starts: two entries that start the same one are the same server."""

import re

# From `uvx --help` (0.12): what takes a value, and what takes none. An option that is in neither may be a newer one.
_UVX_VALUES = frozenset("""
    --from --with --with-editable --with-requirements --constraints --build-constraints --overrides --env-file
    --python-platform --torch-backend --index --default-index --index-url --extra-index-url --find-links
    --index-strategy --keyring-provider --upgrade-package --upgrade-group --resolution --prerelease --prerelease-package
    --fork-strategy --exclude-newer --exclude-newer-package --no-sources-package --reinstall-package --link-mode
    --config-setting --config-settings-package --no-build-isolation-package --no-build-package --no-binary-package
    --cache-dir --refresh-package --python --color --allow-insecure-host --directory --project --config-file
    -w -c -b -i -f -P -C -p
""".split())
_UVX_FLAGS = frozenset("""
    --isolated --no-env-file --lfs --no-index --upgrade --no-sources --reinstall --compile-bytecode --no-build-isolation
    --no-build --no-binary --no-cache --refresh --managed-python --no-managed-python --no-python-downloads --quiet
    --verbose --system-certs --offline --no-progress --no-config -U -n -q -v
""".split())
# From the definitions of npm 10, as npx reads them. It takes the next word for the value of any option that is no switch.
_NPX_VALUES = frozenset("""
    --package -p --registry --reg --cache --userconfig --globalconfig --prefix -C --loglevel --workspace -w --tag --before
    --cafile --ca --cert --key --proxy --https-proxy --noproxy --node-options --script-shell --shell --user-agent --scope
    --fetch-retries --fetch-timeout --location -L --omit --include --cpu --os --libc --logs-dir --logs-max
""".split())
_NPX_FLAGS = frozenset("""
    --yes -y --no --no-install --quiet -q --silent -s --verbose -d --prefer-offline --prefer-online --offline --force -f
    --global -g --ignore-scripts --legacy-peer-deps --strict-ssl --json --include-workspace-root --workspaces --progress
""".split())

_PYTHON_PACKAGE = re.compile(
    r"([a-z0-9](?:[a-z0-9._-]*[a-z0-9])?)\s*(?:\[[^\]]*\])?\s*(?:@[\w.+!*-]+|[=<>~!][^:/@;]*)?", re.I | re.A,
)
_NPM_PACKAGE = re.compile(r"((?:@[\w.~-]+/)?[\w~-][\w.~-]*)(?:@[^:/]*)?", re.I | re.A)
_FILE = re.compile(r"\.(?:whl|zip|tgz|tar|gz|bz2|xz|py)$", re.I)
_PYTHON_ITSELF = re.compile(r"python[\d.]*w?", re.I)  # uvx starts the interpreter, which runs whatever the arguments say


def _name(command: str, spec: str) -> str | None:
    """The name in a requirement without its version. None for a file, an address, or what another name hides in."""
    spec = spec.strip()
    if _FILE.search(spec):
        return None
    if command == "npx":
        found = _NPM_PACKAGE.fullmatch(spec)
        return found[1].lower() if found else None
    found = _PYTHON_PACKAGE.fullmatch(spec)
    return re.sub(r"[-_.]+", "-", found[1]).lower() if found else None  # PEP 503


def packages_of(command: str, args: list[str]) -> frozenset[str] | None:
    """The packages that this command line starts a program of. None when that cannot be told with certainty."""
    values, flags, naming = (
        (_NPX_VALUES, _NPX_FLAGS, {"--package", "-p"}) if command == "npx" else (_UVX_VALUES, _UVX_FLAGS, {"--from"})
    )
    specs: list[str] = []
    program = ""
    words = iter(args)
    for word in words:
        if word == "--":
            program = next(words, "")
            break
        if not word.startswith("-"):
            program = word
            break
        option, has_value, value = word.partition("=")
        if option in values:
            if not has_value:
                value = next(words, "")
            if option in naming:
                specs.append(value)
        elif option not in flags:
            return None
    if not program or (command == "uvx" and _PYTHON_ITSELF.fullmatch(_name(command, program) or "")):
        return None
    names = {_name(command, spec) for spec in specs or [program]}
    return None if None in names else frozenset(names)
