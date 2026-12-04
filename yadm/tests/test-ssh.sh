#!/bin/sh

set -eu

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(git rev-parse --show-toplevel 2>/dev/null)

case "$0" in
    *bash*) echo "running under bash"; . "$REPO_ROOT/yadm/functions/bash-logger.bash"; alias echo='logger INFO';;
esac

case "$SCRIPT_DIR" in
		*dotfiles*)
			echo "Running outside of a yadm user repo. Inside a test environment"
			YADM_ROOT="$REPO_ROOT/yadm"

			;;
		*)
			echo "Running as a yadm cloned repo. User environment (not testing)"
			YADM_ROOT="$REPO_ROOT/yadm"
			;;
esac

export YADM_ROOT
INIT_SCRIPT="$YADM_ROOT/tests/init-yadm-test.sh"

echo "REPO_ROOT: $REPO_ROOT"

echo "YADM_ROOT: $YADM_ROOT"
echo "INIT_SCRIPT: $INIT_SCRIPT"


. "$INIT_SCRIPT"


START_SCRIPT="$YADM_ROOT/scripts/ssh/start-ssh-agent.sh"
REPO_ROOT="$YADM_ROOT"

run_shell_case() {
  shell_name=$1
  shell_bin=$1

  if ! command -v "$shell_bin" >/dev/null 2>&1; then
    echo "SKIP: $shell_name is not installed" >&2
    return 0
  fi

  shell_command=$(cat <<EOF
. '$INIT_SCRIPT'
[ "\$YADM_TEST" = 1 ] || { echo "ERROR: YADM_TEST should be enabled" >&2; exit 1; }
[ "\$YADM_ROOT" = '$REPO_ROOT' ] || { echo "ERROR: YADM_ROOT should resolve to repo root" >&2; exit 1; }
[ "\$HOME" = "\$YADM_TEST_HOME" ] || { echo "ERROR: HOME should point at the isolated test home" >&2; exit 1; }
[ "\$HOME" != "\$YADM_ORIGINAL_HOME" ] || { echo "ERROR: HOME was not isolated" >&2; exit 1; }
[ -d "\$HOME/.ssh" ] || { echo "ERROR: isolated HOME is missing .ssh" >&2; exit 1; }
YADM_SCRIPT_ROOT='$REPO_ROOT/yadm'
YADM_ROOT="\$YADM_SCRIPT_ROOT"
. '$START_SCRIPT'
command -v bootstrap_ssh_agent >/dev/null 2>&1 || { echo "ERROR: bootstrap_ssh_agent missing after source" >&2; exit 1; }
command -v require_ssh_tools >/dev/null 2>&1 || { echo "ERROR: require_ssh_tools missing after source" >&2; exit 1; }
YADM_ROOT="\$YADM_SCRIPT_ROOT" '$START_SCRIPT' --quiet >/dev/null 2>&1 || exit 1
EOF
)

  "$shell_bin" -c "$shell_command"
}

main() {
  run_shell_case "${SHELL_NAME:-sh}" "${SHELL_BIN:-sh}"
}

main "$@"